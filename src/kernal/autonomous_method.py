"""Goal and obligation directed native research, with independently checked outcomes."""

import hashlib
import time
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import native_math as math
from .autonomous_input import FAMILY, interpretations_for
from .autonomous_semantics import final_candidate, operationalize, prepare_provider
from .composition import (
    check,
    conjunction,
    instantiate,
    render,
    substitute,
    synthesize_graph,
    translated,
    verify_graph,
)
from .goal_graph import local, relation
from .methods import MethodCapability, MethodOutcome, PlanningOperation
from .mmt_worker import WorkerTransportError
from .plan_inputs import input_refs
from .recipes import make_recipe, rebind
from .semantic_session import SemanticSession, digest, merge_files
from .state import Ref, ResearchError


ROOT_CHECKS = (
    "coverage", "consistency", "non_augmentation", "final_source",
    "evidence_accepted", "conditions_discharged",
)
RESEARCH_FAILURES = (ResearchError, TimeoutError, OSError, RuntimeError, ValueError)


@dataclass
class _Contribution:
    declarations: list = field(default_factory=list)
    results: list = field(default_factory=list)
    judgments: list = field(default_factory=list)
    imports: list = field(default_factory=list)
    candidate: dict | None = None
    effect: str = "inconclusive"


def _ready_target(target):
    return "names" in target and target.get("domain_status") == "sat"


def _target_files(files, target):
    needed = set(target.get("source_paths", []))
    return [
        f for f in files
        if f["archive"] in ("MMT/urtheories", "Noema/core")
        or f["path"] == "META-INF/MANIFEST.MF"
        or "archives/" + f["archive"] + "/" + f["path"] in needed
    ]


class AutonomousResearchMethod:
    def describe(self):
        paths = [p for p in Path(__file__).parent.glob("*.py")] + list(
            Path(__file__).parent.glob("worker/src/main/scala/noema/*.scala")
        )
        version = hashlib.sha256(
            b"".join(p.read_bytes() for p in sorted(paths))
        ).hexdigest()
        return MethodCapability(
            "autonomous-research",
            "1+" + version,
            FAMILY,
            "Int/Bool QF-LIA",
            (
                "operationalize",
                "refine",
                "compose",
                "map",
                "construct",
                "condition",
                "conditions",
                "equation",
                "replay",
                "accept",
            ),
            ("explicit native semantics", "nonempty declared domain"),
            (
                "supported",
                "conditional",
                "counterexample",
                "unknown",
                "unsupported",
                "failed",
            ),
            ("method_support",),
            (
                "finite candidate scope",
                "no general natural-language interpretation",
                "no independent proof certificate",
            ),
            (
                PlanningOperation(
                    "replay", ("candidate_generation",),
                    ("target", "saved_recipe", "provider_contract"), ("candidate",),
                ),
                PlanningOperation(
                    "compose", ("candidate_generation",),
                    ("target", "provider_contract"), ("candidate", "conditional_candidate"),
                ),
                PlanningOperation(
                    "construct", ("candidate_generation",),
                    ("target",), ("candidate",),
                ),
                PlanningOperation(
                    "conditions", ("candidate_generation",),
                    ("target", "conditional_candidate"), ("candidate",),
                ),
            ),
        )

    def ready(self, request):
        return request.family == FAMILY

    def planning_ready(self, request, operation):
        spec = deepcopy(request.contents["spec"])
        spec.update(
            route_kind=operation.operation_id,
            route_method_id=self.describe().method_id,
            route_method_version=self.describe().version,
        )
        return self.ready(replace(
            request,
            contents={**request.contents, "spec": spec},
        ))

    def handle(self, request):
        spec = request.contents["spec"]
        data = request.contents["research"]
        prior = data["previous"]
        record = {
            "role": "StudyRecord",
            "family": FAMILY,
            "schema": 1,
            "input_refs": [r.json() for r in request.refs.values()],
            "root_problem_ref": data["root"],
            "files": spec["files"],
            "worker": [],
            "method_results": [],
            "basis_type": "method_support",
            "diagnostics": list(data["diagnostics"]),
        }
        paths = sorted(Path(__file__).parent.glob("*.py")) + sorted(
            Path(__file__).parent.glob("worker/src/main/scala/noema/*.scala")
        )
        record["implementation_sources"] = [
            {
                "path": str(p.relative_to(Path(__file__).parent)),
                "text": p.read_text(),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in paths
        ]
        if prior:
            record["previous_evidence_refs"] = [prior["ref"]]
        progress = deepcopy(prior["content"].get("progress", {})) if prior else {}
        record["progress"] = progress
        if prior:
            for key in (
                "target", "targets", "interpretations", "evaluated_candidates",
                "accepted_interpretations", "interpretation_evaluations",
            ):
                if key in prior["content"]:
                    record[key] = deepcopy(prior["content"][key])
        deadline = time.monotonic() + request.timeout_ms / 1000
        contribution = _Contribution()
        status = "completed"
        try:
            if request.problem_ref.json() == data["root"]:
                reason = self._root(request, record, contribution, deadline)
            else:
                reason = self._route(request, record, contribution, deadline)
        except RESEARCH_FAILURES as exc:
            transient = isinstance(exc, (TimeoutError, OSError, WorkerTransportError))
            status = "failed" if transient else "unsupported"
            reason = "execution_incomplete" if transient else "unsupported"
            record["diagnostics"].append(
                {"category": "worker" if transient else "research", "message": str(exc)}
            )
            progress = deepcopy(prior["content"].get("progress", {})) if prior else {}
            progress.update(
                done=True, retryable=transient, budget=request.timeout_ms,
                corpus_key=data["corpus_key"],
            )
            record["progress"] = progress
            contribution = _Contribution()
        candidate, effect = contribution.candidate, contribution.effect
        declarations = contribution.declarations
        # Fine-grained checks become independently addressable obligations. Their
        # query, context and evidence remain exact; graph reachability proves nothing.
        from .goal_graph import check_obligations

        if status == "completed":
            declarations.extend(
                check_obligations(
                    request, record, candidate is not None, effect == "answered"
                )
            )
        record["outcome"] = {
            "operation_status": status,
            "method_result": "supported"
            if effect == "answered"
            else candidate.get("assessment", "incomplete")
            if candidate
            else "incomplete",
            "contribution": effect,
            "reason": reason,
            "obligations": record.get("target", {}).get(
                "obligations", spec["obligations"]
            ),
            "open_conditions": candidate.get("open_conditions", [])
            if candidate
            else [],
        }
        declarations.insert(
            0, {"local_id": "record", "kind": "evidence", "content": record}
        )
        return MethodOutcome(
            status,
            effect,
            reason,
            tuple(declarations),
            tuple(contribution.results),
            ("record",),
            tuple(contribution.judgments),
            reason,
            imported_refs=tuple(dict.fromkeys(contribution.imports)),
        )

    def _root(self, request, record, contribution, deadline):
        spec = request.contents["spec"]
        raw = spec["input"]
        branches = interpretations_for(raw)
        selected = raw.get("selected_interpretation")
        required = [b["id"] for b in branches if selected is None or selected == b["id"]]
        record["interpretation_delivery"] = raw.get("interpretation_delivery", "common_artifact")
        initial = "target" not in record
        if initial:
            self._operationalize(request, record, branches, required, deadline)
        elif "targets" not in record and required == ["default"]:
            # Old single-target StudyRecords predate interpretation maps.
            target = record["target"]
            ready = _ready_target(target)
            record["targets"] = {"default": target} if ready else {}
            record["interpretations"] = [{"id": "default", "status": "ready" if ready else "open"}]

        branch_records = {b["id"]: b for b in record.get("interpretations", [])}
        targets = {
            key: record["targets"][key] for key in required
            if key in record.get("targets", {}) and _ready_target(record["targets"][key])
            and record["targets"][key].get("interpretation_id", "default") == key
            and branch_records.get(key, {}).get("status") in (
                "ready", "candidate_supported_root_open", "accepted",
            )
        }
        if not targets:
            record["accepted_interpretations"] = {}
            record["progress"]["done"] = True
            if len(required) == 1:
                return branch_records.get(required[0], {}).get("reason") or "interpretation_operationalization_open"
            return "interpretation_operationalization_open"
        record["target"] = next(iter(targets.values()))
        if initial:
            contribution.declarations.extend(self._target_declarations(request, targets))

        if request.contents.get("focus_candidates") or record.get("accepted_interpretations"):
            self._evaluate_candidates(request, record, targets, required, deadline)
            if all(key in record["accepted_interpretations"] for key in required):
                self._publish_answer(request, record, required, targets, contribution)
                return "root_target_accepted" if len(required) == 1 else "all_interpretations_accepted"

        plan_reason = self._plan(request, record, targets, required, contribution, initial)
        if len(targets) < len(required):
            return "interpretation_operationalization_open"
        if request.contents.get("focus_candidates"):
            return "interpretation_or_goal_obligations_open"
        return plan_reason

    def _operationalize(self, request, record, branches, required, deadline):
        spec = request.contents["spec"]
        targets, statuses = {}, []
        with SemanticSession(spec["files"], deadline, record) as session:
            for branch in branches:
                key = branch["id"]
                if key not in required:
                    statuses.append({"id": key, "status": "not_selected"})
                    continue
                session.used_paths = set()
                try:
                    target = operationalize(session, spec, record, branch)
                except RESEARCH_FAILURES as exc:
                    if len(required) == 1:
                        raise
                    record["diagnostics"].append({
                        "category": "operationalization", "interpretation_id": key,
                        "message": str(exc),
                    })
                    target = {"reason": "interpretation_operationalization_open"}
                target["interpretation_id"] = key
                ready = _ready_target(target)
                statuses.append({
                    "id": key, "status": "ready" if ready else "open",
                    "reason": target.get("reason"),
                })
                if ready:
                    targets[key] = target
                record.setdefault("target", target)
        record.update(targets=targets, interpretations=statuses)

    def _plan(self, request, record, targets, required, contribution, initial):
        data = request.contents["research"]
        plans = data.get("plans", [])
        missing = data.get("missing_planning_operations", [])
        if plans and not (missing or data.get("replan_required")):
            return "interpretation_or_goal_obligations_open"
        operations = [
            op for op in data.get("planning_operations", []) if op["interpretation_id"] in targets
        ]
        if not operations:
            record["progress"]["done"] = True
            return "no_compatible_planning_operation"
        generation = max((p["generation"] for p in plans), default=0) + 1
        contribution.declarations.extend(self._routes(
            request, targets, operations if initial else [op for op in missing if op in operations],
            generation, parent_ref=plans[-1]["ref"] if plans else None,
            complete_operations=operations, registry_key=data.get("planning_registry"),
            input_state_ref=data["planning_state_ref"], required=required,
        ))
        record["plan_generation"] = generation
        if initial:
            return "goal_operationalized"
        if missing:
            return "planning_capabilities_expanded"
        return "plan_regenerated" if plans else "plan_initialized"

    def _target_declarations(self, request, targets):
        declarations = []
        for branch_id, target in targets.items():
            prefix = (
                "" if branch_id == "default"
                else "interpretation_" + branch_id + "_"
            )
            for kind, assessment in target["obligations"].items():
                name = prefix + "obligation_" + kind
                declarations.append({
                    "local_id": name,
                    "kind": "knowledge",
                    "content": {
                        "role": "Obligation", "schema": 1,
                        "root_problem_ref": request.problem_ref.json(),
                        "interpretation_id": branch_id,
                        "kind": kind, "assessment": assessment,
                        "basis_type": "method_support",
                    },
                })
                declarations.append(relation(
                    name + "_dependency", "obligation_dependency",
                    [("goal", request.problem_ref.json()),
                     ("obligation", local(name))],
                    basis=[local("record")],
                ))
            for index, refinement in enumerate(target["refinements"]):
                name = prefix + "refinement_" + str(index)
                declarations.append({
                    "local_id": name, "kind": "knowledge",
                    "content": {
                        "role": "Obligation", "schema": 1,
                        "root_problem_ref": request.problem_ref.json(),
                        "interpretation_id": branch_id,
                        "kind": "goal_refinement", **refinement,
                    },
                })
                declarations.append(relation(
                    name + "_relation", "goal_refinement",
                    [("goal", request.problem_ref.json()),
                     ("refinement", local(name))],
                    basis=[local("record")],
                ))
            for index, equation in enumerate(target["equations"]):
                name = prefix + "equation_" + str(index)
                declarations.append({
                    "local_id": name, "kind": "knowledge",
                    "content": {
                        "role": "integer_solution", "schema": 1,
                        "interpretation_id": branch_id, **equation,
                    },
                })
        return declarations

    def _saved_support(self, entry, target):
        artifact = entry.get("candidate", {})
        checks = entry.get("checks", {})
        return (
            artifact.get("role") == "python_function"
            and artifact.get("autonomous_contract", {}).get("target") == target
            and entry.get("candidate_ref") is not None
            and entry.get("target_identity") == digest(target)
            and entry.get("artifact_identity") == digest(artifact)
            and isinstance(artifact.get("source"), str)
            and entry.get("source_identity") == artifact.get("source_identity") == digest(artifact["source"])
            and set(checks) == set(ROOT_CHECKS)
            and all(checks[key] is True for key in ROOT_CHECKS)
        )

    def _evaluate_candidates(self, request, record, targets, required, deadline):
        indexed = record["interpretation_delivery"] == "per_interpretation"
        previous = record.get("accepted_interpretations", {})
        accepted = {
            key: entry for key, entry in previous.items()
            if key in targets and self._saved_support(entry, targets[key])
        }
        if not indexed and len({e["source_identity"] for e in accepted.values()}) > 1:
            accepted.clear()
        # Older records can identify the exact proposal to recheck, even when
        # they lack the evidence needed to reuse their saved artifact directly.
        recheck = {
            digest(entry["candidate_ref"]) for key, entry in previous.items()
            if key in targets and key not in accepted and entry.get("candidate_ref")
        }
        candidates = list(request.contents.get("focus_candidates", []))
        candidates.extend(
            item for item in request.contents.get("candidate_pool", [])
            if digest(item["ref"]) in recheck
        )
        evaluated = record.setdefault("evaluated_candidates", [])
        evaluations = record.setdefault("interpretation_evaluations", {})
        seen = set(evaluated) - recheck
        for item in candidates:
            if time.monotonic() >= deadline:
                break
            ref_key = digest(item["ref"])
            if ref_key in seen:
                continue
            seen.add(ref_key)
            if ref_key not in evaluated:
                evaluated.append(ref_key)
            proposal = item["content"]
            origin = proposal.get("interpretation_id", "default")
            if origin not in targets or proposal.get("assessment") != "supported":
                continue
            if indexed and origin in accepted:
                continue
            scope = {origin: targets[origin]} if indexed else targets
            support = self._check_proposal(request, record, item, scope, deadline)
            if indexed:
                accepted.update(support)
            elif len(support) > len(accepted):
                accepted = support
            if all(key in accepted for key in required):
                break
        record["accepted_interpretations"] = accepted
        for key, entry in accepted.items():
            evaluations[key] = entry["checks"]
        for branch in record["interpretations"]:
            if branch["id"] in accepted:
                branch["status"] = "candidate_supported_root_open"
            elif branch["id"] in targets:
                branch["status"] = "ready"

    def _check_proposal(self, request, record, item, targets, deadline):
        spec = request.contents["spec"]
        proposal = item["content"]
        support = {}
        try:
            # Check the exact proposed body in a closure consistent with every
            # target it will be delivered against.
            files = merge_files(proposal["files"], *(
                _target_files(spec["files"], target) for target in targets.values()
            ))
            with SemanticSession(files, deadline, record) as session:
                for key, target in targets.items():
                    start = len(record["method_results"])
                    artifact = final_candidate(session, proposal["body"], target, record, files)
                    for result in record["method_results"][start:]:
                        result.update(interpretation_id=key, candidate_ref=item["ref"])
                    checks = {
                        name: target["obligations"].get(name) == "established"
                        for name in ("coverage", "consistency", "non_augmentation")
                    }
                    checks.update(
                        final_source=artifact is not None,
                        evidence_accepted="method_support" in spec["goal"].get(
                            "acceptable_evidence", ["method_support"]
                        ),
                        conditions_discharged=artifact is not None and proposal.get("open_conditions") == [],
                    )
                    record["interpretation_evaluations"][key] = checks
                    if all(checks.values()):
                        artifact = {**artifact, "interpretation_id": key}
                        support[key] = {
                            "candidate_ref": item["ref"], "candidate": artifact,
                            "judgment_refs": item.get("judgment_refs", []),
                            "evidence_refs": item.get("evidence_refs", []),
                            "checks": checks, "source_identity": artifact["source_identity"],
                            "target_identity": digest(target), "artifact_identity": digest(artifact),
                        }
            record["files"] = files
        except (*RESEARCH_FAILURES, KeyError, TypeError, IndexError) as exc:
            record["diagnostics"].append({
                "category": "root_candidate_check", "candidate_ref": item["ref"],
                "message": str(exc),
            })
        if len({entry["source_identity"] for entry in support.values()}) > 1:
            record["diagnostics"].append({
                "category": "root_candidate_check", "candidate_ref": item["ref"],
                "message": "The interpretations produced different delivered sources.",
            })
            return {}
        return support

    def _publish_answer(self, request, record, required, targets, contribution):
        accepted = record["accepted_interpretations"]
        record["acceptance"] = {
            name: all(accepted[key]["checks"][name] for key in required) for name in ROOT_CHECKS
        }
        indexed = record["interpretation_delivery"] == "per_interpretation"
        sources = []
        for index, key in enumerate(required):
            entry = accepted[key]
            suffix = "" if len(required) == 1 else "_" + str(index)
            result = "accepted" + suffix if indexed else "accepted"
            judgment = "root_judgment" + suffix
            if result not in contribution.results:
                contribution.declarations.append({
                    "local_id": result, "kind": "knowledge", "content": entry["candidate"],
                })
                contribution.results.append(result)
            contribution.declarations.extend([
                self._judgment(judgment, local(result), targets[key], []),
                relation(
                    "acceptance" + suffix, "evidence_support",
                    [("candidate", entry["candidate_ref"]), ("result", local(result)),
                     ("goal", request.problem_ref.json())],
                    basis=[local("record"), local(judgment)], content={"interpretation_id": key},
                ),
            ])
            contribution.judgments.append(judgment)
            contribution.imports.extend(
                Ref(**ref) for ref in [entry["candidate_ref"], *entry["judgment_refs"], *entry["evidence_refs"]]
            )
            sources.append({
                "interpretation_id": key, "ref": entry["candidate_ref"],
                "judgment_refs": entry["judgment_refs"], "evidence_refs": entry["evidence_refs"],
            })
        for branch in record["interpretations"]:
            if branch["id"] in accepted:
                branch["status"] = "accepted"
        record["accepted_candidate"] = sources[0] if len(sources) == 1 else sources
        contribution.effect = "answered"

    def _route(self, request, record, contribution, deadline):
        spec = request.contents["spec"]
        data = request.contents["research"]
        target = record["target"] = spec["target"]
        progress = record["progress"]
        branch = spec.get("interpretation_id", "default")
        inputs = input_refs(request.contents.get("planning_inputs", {}))
        record["planning_inputs"] = inputs
        conditional = [
            item for item in data["candidates"]
            if item["content"].get("interpretation_id", "default") == branch
            and item["content"].get("assessment") == "conditional"
            and ("conditional_candidate" not in inputs or item["ref"] in inputs["conditional_candidate"])
        ]
        scope = digest({"branch": branch, "files": spec["files"], "target": target})
        if progress.get("corpus_key") != data["corpus_key"] or progress.get("scope") != scope:
            progress.clear()
            progress.update(corpus_key=data["corpus_key"], scope=scope, done=False)
        if progress.get("retryable") and request.timeout_ms > progress.get("budget", 0):
            progress["done"] = False
            if progress.get("unavailable"):
                progress.pop("providers", None)
        progress["budget"] = request.timeout_ms
        kind = spec["route_kind"]
        if kind in ("compose", "replay") and (kind != "replay" or data["recipes"]):
            providers, files = self._providers(request, target, progress, record, deadline)
        else:
            providers, files = {}, spec["files"]
        if kind == "conditions":
            files = merge_files(files, *(item["content"]["files"] for item in conditional))
        record["files"] = files
        with SemanticSession(files, deadline, record) as session:
            if kind == "construct":
                candidate, reason = self._construct(session, target, progress, record, files)
            elif kind == "compose":
                candidate, reason = self._compose(session, providers, target, progress, record, files)
            elif kind == "conditions":
                candidate, reason = self._conditions(session, conditional, target, progress, record, files)
            elif kind == "replay":
                candidate, reason = self._replay(session, request, providers, target, progress, record, files)
            else:
                raise ResearchError("unknown autonomous route operation")
            if candidate:
                artifact = self._route_artifact(session, candidate, target, record, files)
                if artifact is None:
                    if kind == "construct":
                        return "candidate_not_established"
                    raise ResearchError("candidate source has no final support")
                candidate.update(artifact=artifact, mmt_lambda=artifact["mmt_lambda"])
                self._publish_candidate(request, candidate, contribution)
        return reason

    def _construct(self, session, target, progress, record, files):
        pre = translated(target["domain"], target["names"])
        post = translated(target["post"], [*target["names"], "answer"])
        expression, ev = math.synthesize(pre, post, session.remaining())
        record["method_results"].append({"role": "direct_synthesis", **ev})
        progress.update(done=True, retryable=expression is None)
        if not expression:
            return None, "synthesis_incomplete"
        body = substitute(
            math.read_smt(expression),
            {p["smt_name"]: p["name"] for p in pre["parameters"]},
        )
        return {
            "body": body, "assessment": "supported", "open_conditions": [],
            "files": files, "derivation": "direct_synthesis",
        }, "constructed_candidate"

    def _route_artifact(self, session, candidate, target, record, files):
        local_target = deepcopy(target)
        if candidate["assessment"] == "conditional":
            local_target["domain"] = conjunction(target["domain"], candidate["guard"])
            local_target["mmt_domain"] = math.expression_to_mmt(
                render(local_target["domain"]), translated("true", target["names"])["parameters"],
            )
        return final_candidate(session, candidate["body"], local_target, record, files)

    def _publish_candidate(self, request, candidate, contribution):
        spec = request.contents["spec"]
        data = request.contents["research"]
        target = spec["target"]
        contribution.candidate = candidate
        candidate.update(
            role="ResearchCandidate",
            schema=1,
            root_problem_ref=data["root"],
            route_problem_ref=request.problem_ref.json(),
            interpretation_id=spec.get("interpretation_id", "default"),
        )
        contribution.declarations.append(
            {
                "local_id": "candidate",
                "kind": "knowledge",
                "content": candidate,
            }
        )
        contribution.results.append("candidate")
        contribution.declarations.append(
            self._judgment(
                "candidate_judgment",
                local("candidate"),
                target,
                candidate.get("open_conditions", []),
            )
        )
        contribution.judgments.append("candidate_judgment")
        contribution.effect = (
            "conditional_result"
            if candidate["assessment"] == "conditional"
            else "inconclusive"
        )
        contribution.declarations.append(
            relation(
                "method_application",
                "method_application",
                [
                    ("problem", request.problem_ref.json()),
                    ("candidate", local("candidate")),
                ],
                basis=[local("record")],
            )
        )
        for j, ref in enumerate(candidate.get("branch_refs", [])):
            contribution.imports.append(Ref(**ref))
            contribution.declarations.append(
                relation(
                    "branch_source_" + str(j),
                    "obligation_dependency",
                    [
                        ("candidate", local("candidate")),
                        ("branch", ref),
                    ],
                    basis=[local("record")],
                )
            )
        if candidate.get("graph"):
            contribution.declarations.append(
                {
                    "local_id": "composition",
                    "kind": "knowledge",
                    "content": {
                        "role": "CompositionCandidate",
                        "schema": 1,
                        "root_problem_ref": data["root"],
                        "graph": candidate["graph"],
                        "obligations": candidate.get("obligations", []),
                    },
                }
            )
            contribution.declarations.append(
                relation(
                    "composition_support",
                    "evidence_support",
                    [
                        ("composition", local("composition")),
                        ("candidate", local("candidate")),
                    ],
                    basis=[local("record")],
                )
            )
        if candidate.get("recipe"):
            candidate["recipe"]["root_problem_ref"] = data["root"]
            candidate["recipe"]["source_names"] = target["names"]
            contribution.declarations.append(
                {
                    "local_id": "recipe",
                    "kind": "knowledge",
                    "content": candidate["recipe"],
                }
            )
        if candidate.get("repair_of"):
            contribution.imports.append(Ref(**candidate["repair_of"]))
            contribution.declarations.append(
                relation(
                    "repair",
                    "repair_of",
                    [
                        ("recipe", candidate["repair_of"]),
                        ("candidate", local("candidate")),
                    ],
                    basis=[local("record")],
                )
            )
        if candidate["assessment"] == "conditional":
            contribution.declarations.append(
                {
                    "local_id": "condition",
                    "kind": "assumption",
                    "content": {
                        "role": "Obligation",
                        "schema": 1,
                        "kind": "sufficient_condition",
                        "assessment": "conditional",
                        "root_problem_ref": data["root"],
                        "mmt_term": math.expression_to_mmt(
                            render(candidate["guard"]),
                            translated("true", target["names"])[
                                "parameters"
                            ],
                        ),
                    },
                }
            )
            contribution.declarations.append(
                relation(
                    "branch",
                    "condition_branch",
                    [
                        ("candidate", local("candidate")),
                        ("condition", local("condition")),
                    ],
                    basis=[local("record")],
                    content={"complement_requires_research": True},
                )
            )

    def _judgment(self, name, target, goal, conditions):
        return {
            "local_id": name,
            "kind": "judgment",
            "target_ref": target,
            "assessment": "supports_within_formal_encoding",
            "claim": "Exact native target and domain under the recorded conditions.",
            "basis_refs": [local("record")],
            "content": {
                "basis_type": "method_support",
                "obligations": goal["obligations"],
                "open_conditions": conditions,
            },
        }

    def _routes(
        self, request, targets, operations, generation, *,
        parent_ref=None, complete_operations=None, registry_key=None,
        input_state_ref=None, required=None,
    ):
        from .planning import build_generation, operation_record, validate_generation

        declarations = []
        raw = request.contents["spec"]["input"]
        branches = {branch["id"]: branch for branch in interpretations_for(raw)}
        for index, operation in enumerate(operations):
            method_id = operation["method_id"]
            interpretation_id = operation["interpretation_id"]
            target = targets[interpretation_id]
            contract = operation_record(
                method_id, operation["operation"], operation["version"],
                interpretation_id,
            )
            kind = operation["operation"].operation_id
            spec = deepcopy(request.contents["spec"])
            spec.update(
                target=target, route_kind=kind, route_method_id=method_id,
                route_method_version=operation["version"], interpretation_id=interpretation_id,
                input=branches[interpretation_id], route_operation=contract,
                files=_target_files(spec["files"], target),
            )
            p = "route_" + str(index) + "_problem"
            s = "route_" + str(index) + "_spec"
            i = "route_" + str(index) + "_interpretation"
            declarations.extend(
                [
                    {"local_id": s, "kind": "knowledge", "content": spec},
                    {
                        "local_id": p,
                        "kind": "problem",
                        "content": {
                            "role": "ResearchRoute",
                            "schema": 1,
                            "root_problem_ref": request.problem_ref.json(),
                            "route_kind": kind,
                            "interpretation_id": interpretation_id,
                            "method_id": method_id,
                            "method_version": operation["version"],
                            "plan_task_id": contract["task_id"],
                            "operation_contract": contract,
                        },
                        "method_input": {
                            "family": FAMILY,
                            "refs": {"spec": local(s), "interpretation": local(i)},
                            "assumption_refs": [],
                        },
                    },
                    {
                        "local_id": i,
                        "kind": "semantic_relation",
                        "relation_type": "operational_definition",
                        "explanation": "A registered method operation that may contribute to candidate generation.",
                        "participants": [
                            {"role": "problem", "ref": local(p)},
                            {"role": "spec", "ref": local(s)},
                        ],
                    },
                    relation(
                        "route_" + str(index) + "_link",
                        "route_candidate",
                        [("root", request.problem_ref.json()), ("route", local(p))],
                        basis=[local("record")],
                    ),
                ]
            )
        all_operations = complete_operations if complete_operations is not None else operations
        complete_records = [
            operation_record(
                item["method_id"], item["operation"], item["version"],
                item["interpretation_id"],
            )
            for item in all_operations
        ]
        plan = build_generation(
            request.problem_ref.json(),
            input_state_ref or request.contents["research"]["planning_state_ref"],
            complete_records,
            generation=generation,
            parent_ref=parent_ref,
            registry_key=registry_key,
        )
        planned = {item["interpretation_id"] for item in complete_records}
        root = next(node for node in plan["nodes"] if node["id"] == "root_goal")
        for branch_id in required:
            if branch_id in planned:
                continue
            suffix = ":" + branch_id if branch_id != "default" else ""
            group = "candidate_generation" + suffix
            accept = "root_acceptance" + suffix
            plan["nodes"].extend([
                {"id": "open:" + group, "kind": "open", "interpretation_id": branch_id,
                 "obligation": "candidate_generation"},
                {"id": group, "kind": "any_of", "interpretation_id": branch_id,
                 "obligation": "candidate_generation", "members": ["open:" + group]},
                {"id": accept, "kind": "task", "operation_id": "accept",
                 "interpretation_id": branch_id, "status_source": "root_record", "depends_on": [group]},
            ])
            root["members"].extend([group, accept])
        validate_generation(plan)
        plan_local = "plan_generation"
        declarations.append({
            "local_id": plan_local, "kind": "knowledge", "content": plan,
        })
        declarations.append(
            relation(
                "plan_generation_link",
                "plan_generation_for",
                [("root", request.problem_ref.json()), ("plan", local(plan_local))],
                basis=[local("record")],
                content={"generation": generation},
            )
        )
        return declarations

    def _providers(self, request, target, progress, record, deadline):
        data = request.contents["research"]
        spec = request.contents["spec"]
        if "providers" in progress:
            return progress["providers"], progress["files"]
        # Share exact-context source checks across alternatives, with their evidence.
        for route in data["routes"]:
            previous = route.get("record")
            cached = previous["content"].get("progress", {}) if previous else {}
            if cached.get("scope") != progress["scope"]:
                continue
            if cached.get("corpus_key") == data["corpus_key"] and "providers" in cached:
                if cached.get("unavailable") and request.timeout_ms > cached.get(
                    "budget", 0
                ):
                    continue
                for key in ("providers", "files", "unavailable"):
                    progress[key] = deepcopy(cached.get(key, []))
                record.setdefault("previous_evidence_refs", []).append(previous["ref"])
                return progress["providers"], progress["files"]
        candidates = list(data["providers"])
        scans = [spec["files"]]
        if data.get("author"):
            scans.append(data["author"]["files"])
        discovered = set()
        for scan in scans:
            with SemanticSession(scan, deadline, record) as session:
                offset = 0
                while True:
                    page = session.rpc(
                        "contract.discover",
                        {"archive_path": "", "offset": offset, "limit": 256},
                    )
                    for query in page["candidates"]:
                        paths = set(query.pop("source_paths"))
                        files = [
                            f
                            for f in scan
                            if f["path"] == "META-INF/MANIFEST.MF"
                            or "archives/" + f["archive"] + "/" + f["path"] in paths
                        ]
                        key = digest({"query": query, "files": files})
                        if key not in discovered:
                            candidates.append(
                                {"origin": "author", "query": query, "files": files}
                            )
                            discovered.add(key)
                    record["diagnostics"].extend(page["diagnostics"])
                    if page["complete"]:
                        break
                    offset = page["next_offset"]
        providers, unavailable = {}, []
        files = spec["files"]
        # Sources with conflicting closures are evaluated separately and are never
        # silently overwritten. Compatible sources form this composition context.
        for provider in candidates:
            try:
                merged = merge_files(files, provider["files"])
                with SemanticSession(merged, deadline, record) as session:
                    component, status = prepare_provider(session, provider, record)
                if component:
                    providers[component["key"]] = component
                    files = merged
                else:
                    unavailable.append(
                        {"source": provider.get("query"), "status": status}
                    )
            except ResearchError as exc:
                unavailable.append(
                    {
                        "source": provider.get("query"),
                        "status": "unsupported",
                        "reason": str(exc),
                    }
                )
        progress.update(providers=providers, files=files, unavailable=unavailable)
        return providers, files

    def _compose(self, session, providers, target, progress, record, files):
        if not providers:
            progress.update(done=True, retryable=bool(progress.get("unavailable")))
            return None, "no_components"
        layer = progress.setdefault("layer", 1)
        node_count = progress.setdefault("nodes", 1)
        samples = progress.setdefault("samples", [])
        blocked = progress.setdefault("blocked", [])
        if not samples:
            domain = check(
                target["domain"],
                target["names"],
                session.remaining(),
                record,
                "initial_sample",
            )
            if domain["result"] != "sat":
                progress.update(done=True, retryable=domain["result"] == "unknown")
                return None, "domain_not_established"
            samples.append(domain["model"])
        if progress.get("pending"):
            graph, ev = progress["pending"]["graph"], progress["pending"]["evidence"]
        else:
            graph, ev = synthesize_graph(
                providers,
                target,
                layer,
                samples,
                blocked,
                session.remaining(),
                nodes=node_count,
            )
        record["method_results"].append({"role": "component_synthesis", **ev})
        if graph is None:
            if ev["result"] == "unsat":
                progress.setdefault("completed_scopes", []).append(
                    {
                        "layer": layer,
                        "nodes": node_count,
                        "complete": not progress.get("unknown_models")
                        and not progress.get("unavailable")
                        and not record.get("diagnostics"),
                    }
                )
                progress["nodes"] = node_count + 1 if node_count < layer else 1
                if node_count == layer:
                    progress["layer"] = layer + 1
                progress["blocked"] = []
                return None, "scope_exhausted"
            progress.update(done=True, retryable=True)
            return None, "search_unknown"
        progress["pending"] = {"graph": graph, "evidence": ev}
        verdict = verify_graph(graph, providers, target, session.remaining, record)
        if verdict["status"] == "unknown":
            progress.update(done=True, retryable=True)
            return None, "candidate_unknown"
        progress.pop("pending", None)
        blocked.append(ev["model"])
        if verdict["status"] not in ("supported", "conditional"):
            return None, verdict["status"]
        if verdict.get("counterexample") and verdict["counterexample"] not in samples:
            samples.append(verdict["counterexample"])
        # Exercise native capture-avoiding substitution on every selected node.
        values = {name: name for name in target["names"]}
        for node in graph["nodes"]:
            component = providers[node["provider"]]
            args = []
            for arg in node["arguments"]:
                from .composition import affine

                expression = affine(
                    arg["coefficients"],
                    [values[v] for v in arg["variables"]],
                    arg["offset"],
                )
                args.append(
                    math.expression_to_mmt(render(expression), [])
                    if not target["names"]
                    else math.expression_to_mmt(
                        render(expression),
                        translated("true", target["names"])["parameters"],
                    )
                )
            # Lambda application is performed by the MMT worker, not a private binder calculus.
            source_body = component["body"]["expanded_term"]
            bindings = []
            for term in args:
                bindings.append("(" + term + ") " + " ".join(target["names"]))
            instantiated = session.instantiate(
                component["theory"],
                source_body,
                ["(" + term + ")" for term in bindings],
                target["names"],
            )
            values[node["id"]] = instantiate(instantiated, target["names"])
        output = graph["output"]
        native_body = affine(
            [output["coefficient"]], [values[output["variable"]]], output["offset"]
        )
        correspondence = check(
            conjunction(target["domain"], ["not", ["=", verdict["body"], native_body]]),
            target["names"],
            session.remaining(),
            record,
            "native_composition_correspondence",
        )
        if correspondence["result"] != "unsat":
            raise ResearchError(
                "native composition does not establish the encoded candidate"
            )
        verdict["body"] = native_body
        candidate = {
            **verdict,
            "assessment": verdict["status"],
            "files": files,
            "providers": providers,
            "open_conditions": []
            if verdict["status"] == "supported"
            else [render(verdict["guard"])],
        }
        if verdict["status"] == "supported":
            candidate["recipe"] = make_recipe(
                graph, providers, target, record["method_results"]
            )
            progress["done"] = True
        return candidate, "verified_composition" if verdict[
            "status"
        ] == "supported" else "conditional_composition"

    def _conditions(self, session, candidates, target, progress, record, files):
        keys = [digest(x["ref"]) for x in candidates]
        if keys == progress.get("candidate_keys") and not progress.get("retryable"):
            progress.update(done=True)
            return None, "no_new_condition_opportunity"
        progress["candidate_keys"] = keys
        if not candidates:
            progress.update(done=True)
            return None, "no_condition_opportunity"
        # A partition program can reuse separately justified conditional candidates.
        body = "0"
        covered = "false"
        used = []
        for item in candidates:
            c = item["content"]
            guard = c["guard"]
            body = ["ite", guard, c["body"], body]
            covered = ["or", covered, guard]
            used.append(item["ref"])
        coverage = check(
            conjunction(target["domain"], ["not", covered]),
            target["names"],
            session.remaining(),
            record,
            "branch_coverage",
        )
        if coverage["result"] == "unsat":
            c = final_candidate(session, body, target, record, files)
            if c:
                return {
                    "body": body,
                    "guard": "true",
                    "assessment": "supported",
                    "open_conditions": [],
                    "files": files,
                    "branch_refs": used,
                }, "complementary_branches_cover_target"
        first = candidates[0]
        c = first["content"]
        complement = conjunction(target["domain"], ["not", c["guard"]])
        active = check(
            complement,
            target["names"],
            session.remaining(),
            record,
            "complement_nonempty",
        )
        if active["result"] != "sat":
            progress.update(done=True, retryable=active["result"] == "unknown")
            return None, "complement_incomplete"
        expression, ev = math.synthesize(
            translated(complement, target["names"]),
            translated(target["post"], [*target["names"], "answer"]),
            session.remaining(),
        )
        record["method_results"].append({"role": "complement_synthesis", **ev})
        progress.update(done=True, retryable=expression is None)
        if expression:
            body = ["ite", c["guard"], c["body"], math.read_smt(expression)]
            final = final_candidate(session, body, target, record, files)
            if final:
                return {
                    "body": body,
                    "guard": "true",
                    "assessment": "supported",
                    "open_conditions": [],
                    "files": files,
                    "branch_refs": [first["ref"]],
                    "branch_guards": [render(c["guard"]), render(["not", c["guard"]])],
                }, "complementary_branch_constructed"
        return None, "complement_unresolved"

    def _replay(self, session, request, providers, target, progress, record, files):
        from .recipes import provider_identity

        recipes = request.contents["research"]["recipes"]
        cursor = progress.get("cursor", 0)
        if cursor >= len(recipes):
            progress.update(done=True)
            return None, "no_more_recipes"
        item = recipes[cursor]
        recipe = item["content"]
        graph = rebind(recipe, target)
        if graph is None:
            progress["cursor"] = cursor + 1
            return None, "recipe_not_relevant"
        mapping = {}
        for key, provider in recipe["providers"].items():
            matches = [
                k
                for k, v in providers.items()
                if provider_identity(v) == provider_identity(provider)
            ]
            if matches:
                mapping[key] = matches[0]
        record["replay"] = {
            "recipe_ref": item["ref"],
            "reasons": recipe["reasons"],
            "missing_nodes": [
                n["id"] for n in graph["nodes"] if n["provider"] not in mapping
            ],
        }
        trials = []
        direct = deepcopy(graph)
        if all(n["provider"] in mapping for n in direct["nodes"]):
            for node in direct["nodes"]:
                node["provider"] = mapping[node["provider"]]
            trials.append((direct, None))
        # A finite local repair replaces a failing component while preserving
        # the surrounding checked topology and bindings. Other alternatives stay live.
        for index, node in enumerate(graph["nodes"]):
            for key, component in sorted(providers.items()):
                if component["arity"] != len(node["arguments"]):
                    continue
                trial = deepcopy(graph)
                valid = True
                for j, current in enumerate(trial["nodes"]):
                    if j == index:
                        current["provider"] = key
                    elif current["provider"] in mapping:
                        current["provider"] = mapping[current["provider"]]
                    else:
                        valid = False
                if valid and all(trial != existing[0] for existing in trials):
                    trials.append((trial, node["id"]))
        index = progress.get("repair_cursor", 0)
        if index >= len(trials):
            progress["cursor"] = cursor + 1
            progress.pop("repair_cursor", None)
            return None, "recipe_requires_further_research"
        trial, repaired = trials[index]
        verdict = verify_graph(trial, providers, target, session.remaining, record)
        if repaired is not None:
            replacement = next(n["provider"] for n in trial["nodes"] if n["id"] == repaired)
            record["replay"]["repair_trial"] = {
                "node": repaired,
                "provider": replacement,
                "status": verdict["status"],
            }
        if verdict["status"] == "unknown":
            progress.update(done=True, retryable=True)
            return None, "recipe_check_unknown"
        progress["repair_cursor"] = index + 1
        if verdict["status"] == "supported":
            progress["cursor"] = cursor + 1
            progress.pop("repair_cursor", None)
            record["replay"]["repaired_node"] = repaired
            return (
                {
                    **verdict,
                    "assessment": "supported",
                    "open_conditions": [],
                    "files": files,
                    "providers": providers,
                    "recipe": make_recipe(
                        trial, providers, target, record["method_results"]
                    ),
                    "repair_of": item["ref"],
                },
                "recipe_locally_repaired"
                if repaired
                else "recipe_replayed_with_new_judgment",
            )
        return None, "recipe_local_obligation_open"
