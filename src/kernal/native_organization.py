"""Create native child research and a continuation without solving either child."""

from copy import deepcopy

from .methods import MethodOutcome
from .native_input import FAMILY
from .state import ResearchError


def organize(request, record):
    spec = request.contents["spec"]
    query = spec["query"]
    if "source_postcondition_ref" not in query:
        raise ResearchError("organization needs the generic function postcondition")
    local = lambda n: {"local_id": n}
    root = request.problem_ref.json()
    declarations = [
        {
            "local_id": "organization_record",
            "kind": "evidence",
            "content": record
            | {
                "role": "StudyRecord",
                "outcome": {
                    "operation_status": "completed",
                    "method_result": "organized",
                    "contribution": "decomposed",
                    "obligations": spec["obligations"],
                    "open_conditions": query.get("conditions", []),
                    "reason": "awaiting_child_results",
                },
            },
        }
    ]
    for kind in ("function", "equation"):
        child = deepcopy(spec)
        child_query = {"theory": query["theory"], "conditions": [], "assumptions": []}
        if kind == "function":
            child_query.update(
                operation="check",
                name="generic_function",
                function_ref=query["function_ref"],
                precondition_ref=query["source_precondition_ref"],
                postcondition_ref=query["source_postcondition_ref"],
            )
            target = query["source_postcondition_ref"]
        else:
            child_query.update(operation="equation", equation_ref=query["equation_ref"])
            target = query["equation_ref"]
        child["query"] = child_query
        child["goal"] = {
            "question": "Evaluate the declared " + kind + " component.",
            "formal_target": target,
            "formal_domain": child_query.get("precondition_ref"),
            "interpretation_basis": "explicit_formal_target",
        }
        declarations += [
            {"local_id": kind + "_spec", "kind": "knowledge", "content": child},
            {
                "local_id": kind + "_problem",
                "kind": "problem",
                "content": {
                    "question": child["goal"]["question"],
                    "parent_problem_ref": root,
                },
                "method_input": {
                    "family": FAMILY,
                    "refs": {
                        "spec": local(kind + "_spec"),
                        "interpretation": local(kind + "_interpretation"),
                        **{
                            n: request.refs[n].json()
                            for n in (
                                "goal_candidate",
                                "composition",
                                "hypothesis_context",
                            )
                        },
                    },
                    "assumption_refs": [],
                },
            },
            {
                "local_id": kind + "_interpretation",
                "kind": "semantic_relation",
                "relation_type": "operational_definition",
                "explanation": "The declared component contract defines the generated subproblem.",
                "participants": [
                    {"role": "problem", "ref": local(kind + "_problem")},
                    {"role": "spec", "ref": local(kind + "_spec")},
                ],
            },
        ]
    declarations += [
        {
            "local_id": "decomposition",
            "kind": "process_link",
            "relation_type": "problem_decomposition",
            "explanation": "Check the generic function and solve the integer boundary before evaluating the unchanged root.",
            "participants": [
                {"role": "parent", "ref": root},
                *[
                    {"role": k + "_problem", "ref": local(k + "_problem")}
                    for k in ("function", "equation")
                ],
            ],
            "basis_refs": [request.refs["spec"].json()],
        },
        {
            "local_id": "continuation",
            "kind": "process_link",
            "relation_type": "method_continuation",
            "explanation": "Resume the same root with exact child results and their judgments.",
            "participants": [
                {"role": "problem", "ref": root},
                {"role": "decomposition", "ref": local("decomposition")},
            ],
            "basis_refs": [local("decomposition")],
            "content": {
                "method_input": {
                    "family": FAMILY,
                    "refs": {
                        **{k: v.json() for k, v in request.refs.items()},
                        **{
                            k: local(k)
                            for k in (
                                "decomposition",
                                "function_problem",
                                "equation_problem",
                            )
                        },
                    },
                    "assumption_refs": [],
                }
            },
        },
    ]
    return MethodOutcome(
        "completed",
        "decomposed",
        "Native child research and continuation saved.",
        tuple(declarations),
        evidence_names=("organization_record",),
        continuation_name="continuation",
    )
