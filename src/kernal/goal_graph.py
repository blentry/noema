"""Immutable research facts and graph projections, owned and published by Core."""

from .autonomous_input import FAMILY
from .semantic_session import digest
from .state import Ref, ResearchError

RELATIONS = {
    "goal_refinement",
    "obligation_dependency",
    "route_candidate",
    "method_application",
    "recipe_application",
    "evidence_support",
    "counterexample",
    "repair_of",
    "condition_branch",
    "plan_generation_for",
}


def local(name):
    return {"local_id": name}


def relation(name, kind, participants, *, basis=(), content=None, explanation=None):
    return {
        "local_id": name,
        "kind": "process_link"
        if kind in ("route_candidate", "method_application", "repair_of")
        else "semantic_relation",
        "relation_type": kind,
        "participants": [{"role": r, "ref": ref} for r, ref in participants],
        "basis_refs": list(basis),
        "content": content or {},
        "explanation": explanation or kind.replace("_", " "),
    }


def latest_record(core, state, problem):
    _, contribution = core._progress(state).get(problem, ("open", None))
    if contribution:
        for ref in core.inspect({"ref": contribution.json()})["evidence_refs"]:
            content = core._content(Ref(**ref))
            if (
                isinstance(content, dict)
                and content.get("role") == "StudyRecord"
                and content.get("family") == FAMILY
            ):
                return {"ref": ref, "content": content}
    return None


def root_problem(core, state, members):
    for ref, kind in members.values():
        if (
            kind != "problem"
            or core._progress(state).get(ref, ("open",))[0] == "superseded"
        ):
            continue
        content = core._content(ref)
        if (
            "goal_ref" in content
            and content.get("method_input", {}).get("family") == FAMILY
        ):
            return ref
    return None


def root_summary(core, state, members):
    root = root_problem(core, state, members)
    if root is None:
        return None
    progress = core._progress(state)
    status, contribution = progress[root]
    record = latest_record(core, state, root)
    routes, obligations, graphs, recipes, plans = [], [], [], [], []
    for ref, kind in members.values():
        if kind not in ("problem", "knowledge", "assumption"):
            continue
        value = core._content(ref)
        if not isinstance(value, dict):
            continue
        if (
            value.get("role") == "ResearchRoute"
            and value.get("root_problem_ref") == root.json()
        ):
            current = latest_record(core, state, ref)
            routes.append(
                {
                    "ref": ref.json(),
                    "kind": value["route_kind"],
                    "interpretation_id": value.get("interpretation_id", "default"),
                    "method_id": value.get("method_id"),
                    "status": progress.get(ref, ("open",))[0],
                    "progress": current["content"].get("progress", {})
                    if current
                    else {},
                    "reason": current["content"].get("outcome", {}).get("reason", "")
                    if current else "not_started",
                }
            )
        if (
            value.get("role") == "Obligation"
            and value.get("root_problem_ref") == root.json()
        ):
            obligations.append({"ref": ref.json(), **value})
        if (
            value.get("role") == "CompositionCandidate"
            and value.get("root_problem_ref") == root.json()
        ):
            graphs.append({"ref": ref.json(), **value})
        if value.get("role") == "PlanGeneration" and value.get("root_problem_ref") == root.json():
            plans.append({"ref": ref.json(), **value})
        if (
            value.get("role") == "DerivationRecipe"
            and value.get("root_problem_ref") == root.json()
        ):
            recipes.append(ref.json())
    accepted = []
    if status == "answered" and contribution:
        accepted = [
            p["ref"]
            for p in core.inspect({"ref": contribution.json()})["content"][
                "participants"
            ]
            if p["role"] == "result"
        ]
    stop_reason = (
        "answered"
        if status == "answered"
        else (record["content"]["outcome"]["reason"] if record else "not_started")
    )
    if (
        status != "answered"
        and routes
        and all(r["progress"].get("done") for r in routes)
    ):
        if any(r["progress"].get("retryable") for r in routes):
            stop_reason = "incomplete"
        elif (
            record
            and record["content"]["outcome"]["reason"]
            == "goal_obligations_or_evidence_open"
        ):
            stop_reason = "unsupported"
        else:
            stop_reason = "unsupported"
    return {
        "root_problem_ref": root.json(),
        "root_status": status,
        "accepted_result_refs": accepted,
        "routes": routes,
        "obligations": obligations,
        "open_obligation_refs": [
            o["ref"]
            for o in obligations
            if o["assessment"] not in ("established", "counterexample")
        ],
        "composition_graphs": graphs,
        "recipe_refs": recipes,
        "plan_generations": sorted(plans, key=lambda item: item["generation"]),
        "interpretations": record["content"].get("interpretations", []) if record else [],
        "stop_reason": stop_reason,
    }


def validate_result(core, request, outcome):
    """Application schema and scientific acceptance defenses at the write boundary."""
    if request.family != FAMILY:
        return
    records = [
        d["content"]
        for d in outcome.declarations
        if d.get("content", {}).get("role") == "StudyRecord"
    ]
    if (
        len(records) != 1
        or records[0].get("family") != FAMILY
        or records[0].get("schema") != 1
    ):
        raise ResearchError("autonomous outcome requires one versioned StudyRecord")
    record = records[0]
    if outcome.contribution == "answered":
        checks = record.get("acceptance", {})
        required = {
            "coverage",
            "consistency",
            "non_augmentation",
            "final_source",
            "evidence_accepted",
            "conditions_discharged",
        }
        if (
            request.problem_ref != request.root_problem_ref
            or set(checks) != required
            or any(v is not True for v in checks.values())
            or record["outcome"].get("open_conditions")
        ):
            raise ResearchError(
                "autonomous answer has unestablished acceptance obligations"
            )
    for d in outcome.declarations:
        c = d.get("content", {})
        if (
            c.get("role")
            in (
                "ResearchRoute",
                "Obligation",
                "DerivationRecipe",
                "CompositionCandidate",
            )
            and c.get("schema") != 1
        ):
            raise ResearchError("unsupported autonomous object schema")


def check_obligations(request, record, has_candidate, root_answer):
    """Expose checks as query-scoped claims; never infer truth from graph edges."""
    declarations = []
    expected_sat = {
        "goal_domain",
        "goal_consistency",
        "target_domain",
        "conditional_domain",
        "provider_domain",
        "historical_domain",
        "complement_nonempty",
        "initial_sample",
        "joint_parameter_constraints",
    }
    for index, result in enumerate(record["method_results"]):
        role = result.get("role", "")
        if "query" not in result or result.get("result") not in {
            "sat",
            "unsat",
            "unknown",
            "unique",
            "empty",
            "infinite",
            "multiple",
            "timeout",
            "unsupported",
        }:
            continue
        expected = (
            "sat"
            if role in expected_sat
            else "unique"
            if role == "parameter_equation"
            else "unsat"
        )
        value = result["result"]
        assessment = (
            "established"
            if value == expected
            else "counterexample"
            if value in {"sat", "unsat"}
            else "unknown"
        )
        name = "check_" + str(index)
        claim = {
            "role": "Obligation",
            "schema": 1,
            "kind": role,
            "root_problem_ref": request.root_problem_ref.json(),
            "owner_problem_ref": request.problem_ref.json(),
            "assessment": assessment,
            "expected_result": expected,
            "method_result": value,
            "query": result["query"],
            "model": result.get("model"),
            "basis_type": "method_support",
        }
        claim["claim_key"] = digest(
            {
                "role": role,
                "query": result["query"],
                "files": [
                    (f["archive"], f["path"], f["sha256"]) for f in record["files"]
                ],
            }
        )
        declarations.append({"local_id": name, "kind": "knowledge", "content": claim})
        declarations.append(
            relation(
                name + "_dependency",
                "obligation_dependency",
                [("problem", request.problem_ref.json()), ("obligation", local(name))],
                basis=[local("record")],
            )
        )
        if assessment == "counterexample":
            declarations.append(
                relation(
                    name + "_counterexample",
                    "counterexample",
                    [
                        ("obligation", local(name)),
                        ("problem", request.problem_ref.json()),
                    ],
                    basis=[local("record")],
                    content={
                        "scope": "this query and these exact inputs",
                        "model": result.get("model"),
                    },
                )
            )
    return declarations
