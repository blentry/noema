"""An MMT-native research attempt with typed method evidence and goal obligations."""

from __future__ import annotations

import base64
import hashlib
import tempfile
import time
from copy import deepcopy
from pathlib import Path

from . import native_math as math
from .methods import MethodCapability, MethodOutcome
from .mmt_runtime import load_runtime
from .mmt_worker import MMTWorkerClient, WorkerTransportError
from .native_input import FAMILY
from .state import Ref, ResearchError


class NativeResearchMethod:
    def describe(self):
        root = Path(__file__).parent
        digest = hashlib.sha256()
        paths = [
            root / name
            for name in (
                "native_method.py",
                "native_math.py",
                "native_input.py",
                "native_organization.py",
                "mmt_worker.py",
            )
        ]
        paths += sorted((root / "worker/src/main/scala").rglob("*.scala"))
        for path in paths:
            digest.update(path.read_bytes())
        return MethodCapability("mmt-research", "1+" + digest.hexdigest(), FAMILY)

    def ready(self, request):
        if request.family != FAMILY or "spec" not in request.contents:
            return False
        if request.contents["spec"]["query"]["operation"] == "adopt":
            return False
        if request.continuation_ref is not None:
            return all(
                request.child_results.get(k) and request.child_judgments.get(k)
                for k in ("function_problem", "equation_problem")
            )
        return True

    def handle(self, request):
        spec = request.contents["spec"]
        query = spec["query"]
        evidence = {
            "role": "StudyRecord",
            "input_refs": [r.json() for r in request.refs.values()],
            "goal": spec["goal"],
            "problem_world": spec["problem_world"],
            "files": spec["files"],
            "worker": [],
            "method_results": [],
            "diagnostics": [],
            "method_capability": {
                "method": "mmt-research/1",
                "fragment": "Int/Bool QF-LIA",
                "operations": [
                    "construct",
                    "check",
                    "equation",
                    "organize",
                    "reassess",
                ],
                "basis": "method_support",
                "not_provided": ["MMT arithmetic proof", "empirical applicability"],
            },
        }
        source_root = Path(__file__).parent
        adapter_paths = [
            source_root / name
            for name in (
                "native_method.py",
                "native_math.py",
                "native_input.py",
                "native_organization.py",
                "mmt_worker.py",
            )
        ]
        adapter_paths += sorted(
            (source_root / "worker/src/main/scala").rglob("*.scala")
        )
        evidence["implementation_sources"] = [
            {
                "path": str(p.relative_to(source_root)),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                "text": p.read_text(),
            }
            for p in adapter_paths
        ]
        outcome = {
            "operation_status": "inconclusive",
            "method_result": "unknown",
            "contribution": "inconclusive",
            "obligations": deepcopy(spec["obligations"]),
            "open_conditions": query.get("conditions", []),
            "reason": "not_evaluated",
        }
        candidate = None
        previous = request.contents.get("previous")
        supports = deepcopy(previous["supports"]) if previous else {}
        if previous:
            candidate = deepcopy(previous["candidate"])
        deadline = time.monotonic() + request.timeout_ms / 1000

        def remaining():
            ms = int((deadline - time.monotonic()) * 1000)
            if ms <= 0:
                raise TimeoutError("research execution budget exhausted")
            return ms

        with tempfile.TemporaryDirectory(prefix="noema-study-") as raw:
            root = Path(raw)
            expected = {}
            for f in spec["files"]:
                data = base64.b64decode(f["bytes_base64"], validate=True)
                if hashlib.sha256(data).hexdigest() != f["sha256"]:
                    raise ResearchError("saved source digest mismatch")
                relative = "archives/" + f["archive"] + "/" + f["path"]
                dest = root / relative
                if not dest.resolve().is_relative_to(root):
                    raise ResearchError("invalid saved source path")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                expected[relative] = f["sha256"]
            try:
                runtime = load_runtime()
                evidence["runtime"] = {
                    k: v
                    for k, v in runtime.items()
                    if k
                    in (
                        "mmt_version",
                        "mmt_sha256",
                        "worker_sha256",
                        "lf_commit",
                        "java_version",
                    )
                }
                with MMTWorkerClient(
                    root, timeout_seconds=max(remaining() / 1000, 0.001)
                ) as worker:

                    def rpc(method, params):
                        worker.timeout_seconds = max(remaining() / 1000, 0.001)
                        entry = {"method": method, "params": deepcopy(params)}
                        evidence["worker"].append(entry)
                        response = worker.request(method, params)
                        entry["response"] = response
                        if response.get("operation_status") != "completed":
                            raise ResearchError(str(response.get("diagnostics", [])))
                        return response

                    loaded = rpc("workspace.load", {"archives": spec["archives"]})
                    actual = {f["path"]: f["sha256"] for f in loaded["input_refs"]}
                    if actual != expected:
                        raise ResearchError(
                            "worker input closure differs from saved bytes"
                        )
                    rpc("document.check", {"document_uri": query["theory"]})
                    if (
                        query["operation"] == "organize"
                        and request.continuation_ref is None
                    ):
                        from .native_organization import organize

                        return organize(request, evidence)
                    common = {"theory": query["theory"], "fragment": "QF_LIA"}

                    def translate(term=None, ref=None):
                        return rpc(
                            "fragment.translate",
                            common | ({"term_ref": ref} if ref else {"term": term}),
                        )

                    if query["operation"] == "equation":
                        if query.get("assumptions"):
                            raise ResearchError(
                                "equation adapter does not interpret additional assumptions"
                            )
                        translated = translate(ref=query["equation_ref"])
                        result = math.equation(translated, remaining())
                        evidence["method_results"].append(result)
                        outcome.update(
                            operation_status="completed",
                            method_result=result["result"],
                            reason="equation_" + result["result"],
                        )
                        if result["result"] == "unique":
                            candidate = {
                                "role": "integer_solution",
                                "values": result["values"],
                                "equation_ref": query["equation_ref"],
                            }
                    else:
                        pre = translate(ref=query["precondition_ref"])
                        post = translate(ref=query["postcondition_ref"])
                        params = pre["parameters"]
                        names = [p["name"] for p in params]
                        if any(p["sort"] != "Int" for p in params) or [
                            p["sort"] for p in post["parameters"]
                        ] != ["Int"] * (len(params) + 1):
                            raise ResearchError(
                                "function contract must use Int inputs and result"
                            )
                        if [p["name"] for p in post["parameters"][:-1]] != names:
                            raise ResearchError(
                                "pre/post parameter correspondence is not explicit"
                            )
                        lam = lambda body: (
                            "[" + ", ".join(n + " : Int" for n in names) + "] " + body
                        )
                        apply = lambda ref, args: (
                            "(☞" + ref + " " + " ".join(args) + ")"
                        )
                        pretext = apply(query["precondition_ref"], names)
                        adopted = [
                            apply(ref, names) for ref in query.get("assumptions", [])
                        ]
                        domaintext = pretext
                        for assumption in adopted:
                            domaintext = "(and " + domaintext + " " + assumption + ")"
                        domain = math.check(translate(lam(domaintext)), remaining())
                        evidence["method_results"].append({"role": "domain", **domain})
                        if domain["result"] != "sat":
                            outcome.update(
                                method_result=domain["result"],
                                reason="empty_domain"
                                if domain["result"] == "unsat"
                                else "domain_unknown",
                            )
                        else:
                            if not candidate:
                                expression = None
                                authority = None
                                if query["operation"] == "organize":
                                    for child in (
                                        "function_problem",
                                        "equation_problem",
                                    ):
                                        results = request.child_results.get(child, ())
                                        if len(results) != 1:
                                            raise ResearchError(
                                                "organization requires one checked result per child"
                                            )
                                        target_ref = results[0][0]
                                        judgments = request.child_judgment_details.get(
                                            child, ()
                                        )
                                        if not any(
                                            j.get("target_ref") == target_ref.json()
                                            and j["content"].get("assessment")
                                            == "supports_within_formal_encoding"
                                            and j.get("evidence_refs")
                                            for j in judgments
                                        ):
                                            raise ResearchError(
                                                "child judgment does not support its exact result"
                                            )
                                    solution = request.child_results[
                                        "equation_problem"
                                    ][0][1]
                                    if (
                                        solution.get("role") != "integer_solution"
                                        or solution.get("equation_ref")
                                        != query["equation_ref"]
                                        or len(solution.get("values", [])) != 1
                                    ):
                                        raise ResearchError(
                                            "equation child must provide a unique solution of this equation"
                                        )
                                    evidence["child_result_refs"] = {
                                        k: request.child_results[k][0][0].json()
                                        for k in (
                                            "function_problem",
                                            "equation_problem",
                                        )
                                    }
                                    evidence["child_judgment_refs"] = {
                                        k: [
                                            r.json() for r in request.child_judgments[k]
                                        ]
                                        for k in (
                                            "function_problem",
                                            "equation_problem",
                                        )
                                    }
                                    bindings = dict(query.get("bindings", {}))
                                    bindings[query["solution_parameter"]] = solution[
                                        "values"
                                    ][0]
                                    source = translate(ref=query["function_ref"])
                                    generic = request.child_results["function_problem"][
                                        0
                                    ][1]
                                    comparison = rpc(
                                        "document.parse",
                                        {
                                            "theory": query["theory"],
                                            "term": source["expanded_term"],
                                            "compare_term": generic["mmt_lambda"],
                                        },
                                    )
                                    if not comparison.get("alpha_equivalent"):
                                        raise ResearchError(
                                            "function child does not match source definition"
                                        )
                                    args = [
                                        bindings.get(p["name"], p["name"])
                                        for p in source["parameters"]
                                    ]
                                    if any(
                                        not (
                                            a in names
                                            or __import__("re").fullmatch(
                                                r"-?[0-9]+", a
                                            )
                                        )
                                        for a in args
                                    ):
                                        raise ResearchError(
                                            "unbound function parameter"
                                        )
                                    source_pre = translate(
                                        lam(
                                            "(and "
                                            + domaintext
                                            + " (not "
                                            + apply(
                                                query["source_precondition_ref"], args
                                            )
                                            + "))"
                                        )
                                    )
                                    applicability = math.check(source_pre, remaining())
                                    evidence["method_results"].append(
                                        {
                                            "role": "source_applicability",
                                            **applicability,
                                        }
                                    )
                                    if applicability["result"] != "unsat":
                                        raise ResearchError(
                                            "source function applicability is not established"
                                        )
                                    instantiated = translate(
                                        lam(apply(query["function_ref"], args))
                                    )
                                    expression = instantiated["expression"]
                                    authority = instantiated["expanded_term"]
                                elif query.get("function_ref"):
                                    function = translate(ref=query["function_ref"])
                                    if function["parameters"] != params:
                                        raise ResearchError(
                                            "function signature differs from contract"
                                        )
                                    expression = function["expression"]
                                    authority = function["expanded_term"]
                                else:
                                    expression, synthesis = math.synthesize(
                                        pre, post, remaining()
                                    )
                                    evidence["method_results"].append(
                                        {"role": "synthesis", **synthesis}
                                    )
                                if expression is None:
                                    raise ResearchError(
                                        "no candidate within the synthesis grammar and budget"
                                    )
                                name = query.get("name", "candidate")
                                source = math.function_source(expression, params, name)
                                authority = authority or math.expression_to_mmt(
                                    expression, params
                                )
                                candidate = {
                                    "role": "python_function",
                                    "name": name,
                                    "source": source,
                                    "mmt_lambda": authority,
                                    "parameters": params,
                                    "source_identity": hashlib.sha256(
                                        source.encode()
                                    ).hexdigest(),
                                    "adoption_contract": {
                                        "query": deepcopy(query),
                                        "files": spec["files"],
                                    },
                                }
                            source = candidate["source"]
                            roundtrip = math.source_to_mmt(
                                source, candidate["name"], params
                            )
                            translate(candidate["mmt_lambda"])
                            # Explicit source alpha check compares after inlining defined MMT functions.
                            alpha = rpc(
                                "document.parse",
                                {
                                    "theory": query["theory"],
                                    "term": candidate["mmt_lambda"],
                                    "compare_term": roundtrip,
                                },
                            )
                            if not alpha.get("alpha_equivalent"):
                                raise ResearchError("Python/MMT alpha roundtrip failed")
                            translated_source = translate(roundtrip)
                            body = translated_source["expression"]
                            from_source = math.expression_to_mmt(body, params)
                            # Apply reparsed final source in a query, never use the authority in its place.
                            source_application = (
                                "((" + from_source + ") " + " ".join(names) + ")"
                            )
                            propertytext = apply(
                                query["postcondition_ref"], [*names, source_application]
                            )
                            final = math.check(
                                translate(
                                    lam(
                                        "(and "
                                        + domaintext
                                        + " (not "
                                        + propertytext
                                        + "))"
                                    )
                                ),
                                remaining(),
                            )
                            evidence["method_results"].append(
                                {"role": "final_source", **final}
                            )
                            conditions = query.get("conditions", [])
                            requested = spec.get("condition_checks", [])
                            for condition in requested:
                                if condition not in conditions:
                                    raise ResearchError(
                                        "check does not belong to this candidate"
                                    )
                                if condition in supports:
                                    continue
                                result = math.check(
                                    translate(
                                        lam(
                                            "(and "
                                            + domaintext
                                            + " (not "
                                            + apply(condition, names)
                                            + "))"
                                        )
                                    ),
                                    remaining(),
                                )
                                evidence["method_results"].append(
                                    {
                                        "role": "condition",
                                        "condition": condition,
                                        **result,
                                    }
                                )
                                if result["result"] == "unsat":
                                    supports[condition] = {
                                        "basis": "cvc5_method_result",
                                        "result": "unsat",
                                    }
                            outcome["open_conditions"] = [
                                c for c in conditions if c not in supports
                            ]
                            outcome.update(
                                operation_status="completed",
                                method_result=final["result"],
                                reason="candidate_" + final["result"],
                            )
                            if final["result"] == "sat":
                                outcome["contribution"] = "candidate_refuted"
                            elif final["result"] == "unsat":
                                outcome["contribution"] = "conditional_result"
                    # Only an explicit formal target can justify equivalence-based operationalization here.
                    if candidate and outcome["method_result"] in ("unsat", "unique"):
                        coverage = spec["goal"].get("formal_target")
                        target = query.get(
                            "postcondition_ref", query.get("equation_ref")
                        )
                        outcome["obligations"]["consistency"] = "established"
                        extra_requirements = any(
                            spec["goal"].get(k)
                            for k in ("constraints", "preferences", "restrictions")
                        )
                        if (
                            coverage == target
                            and spec["goal"].get("interpretation_basis")
                            == "explicit_formal_target"
                            and not extra_requirements
                        ):
                            outcome["obligations"]["coverage"] = "established"
                            domain_matches = query["operation"] == "equation" or spec[
                                "goal"
                            ].get("formal_domain") == query.get("precondition_ref")
                            outcome["obligations"]["non_augmentation"] = (
                                (
                                    "established"
                                    if not query.get("assumptions")
                                    else "conditional"
                                )
                                if domain_matches
                                else "unknown"
                            )
                        acceptable = spec["goal"].get(
                            "acceptable_evidence", ["method_support"]
                        )
                        if (
                            all(
                                s == "established"
                                for s in outcome["obligations"].values()
                            )
                            and not outcome["open_conditions"]
                            and "method_support" in acceptable
                        ):
                            outcome["contribution"] = "answered"
                            outcome["reason"] = (
                                "target_supported_within_declared_encoding"
                            )
                        else:
                            outcome["contribution"] = "conditional_result"
                            outcome["reason"] = "goal_obligations_or_conditions_open"
                    evidence["stderr"] = worker.stderr_tail()
            except (
                ResearchError,
                TimeoutError,
                OSError,
                ValueError,
                RuntimeError,
            ) as exc:
                execution_failure = isinstance(
                    exc, (OSError, TimeoutError, WorkerTransportError)
                )
                outcome.update(
                    operation_status="failed" if execution_failure else "unsupported",
                    reason=str(exc),
                )
                evidence["diagnostics"].append(
                    {
                        "category": "worker" if execution_failure else "method",
                        "message": str(exc),
                    }
                )
        evidence["outcome"] = outcome
        evidence["goal_candidate_ref"] = request.refs["goal_candidate"].json()
        evidence["composition_candidate_ref"] = request.refs["composition"].json()
        evidence["condition_supports"] = supports
        if previous:
            evidence["previous_evidence_refs"] = previous["evidence_refs"]
        declarations = [
            {"local_id": "study_record", "kind": "evidence", "content": evidence}
        ]
        results = ()
        judgments = ()
        if candidate:
            if not previous:
                declarations.append(
                    {
                        "local_id": "native_candidate",
                        "kind": "knowledge",
                        "content": candidate,
                    }
                )
                results = ("native_candidate",)
            if (
                outcome["method_result"] in ("unsat", "unique", "sat")
                and outcome["operation_status"] == "completed"
            ):
                declarations.append(
                    {
                        "local_id": "native_judgment",
                        "kind": "judgment",
                        "target_ref": previous["ref"]
                        if previous
                        else {"local_id": "native_candidate"},
                        "assessment": "refutes_candidate"
                        if outcome["method_result"] == "sat"
                        else "supports_within_formal_encoding",
                        "claim": "Method result for the exact recorded source and declared input domain.",
                        "basis_refs": [{"local_id": "study_record"}],
                        "content": {
                            "basis_type": "method_support",
                            "spec_ref": request.refs["spec"].json(),
                            "hypothesis_dependencies": query.get("assumptions", []),
                            "obligations": outcome["obligations"],
                            "open_conditions": outcome["open_conditions"],
                        },
                    }
                )
                judgments = ("native_judgment",)
        if outcome["contribution"] == "answered" and not judgments:
            outcome["contribution"] = "inconclusive"
        return MethodOutcome(
            outcome["operation_status"],
            outcome["contribution"],
            outcome["reason"],
            tuple(declarations),
            results,
            ("study_record",),
            judgments,
            outcome["reason"],
            existing_result_refs=(Ref(**previous["ref"]),) if previous else (),
        )
