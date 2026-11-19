"""Structured property applications; mathematical definitions remain native MMT."""

import keyword
import re
from copy import deepcopy

from .knowledge_query import author_snapshot
from .native_input import freeze_sources
from .semantic_session import merge_files
from .state import ResearchError

FAMILY = "autonomous_research_v1"


def identifier(value):
    return (
        isinstance(value, str)
        and value.isidentifier()
        and not keyword.iskeyword(value)
        and not value.startswith("_")
        and value != "answer"
        and not re.fullmatch(r"n[0-9]+", value)
    )


def _validate_interpretation(branch, inputs, output, function_name):
    if not isinstance(branch, dict):
        raise ResearchError("interpretation candidates must be objects")
    allowed = {
        "id", "properties", "domain", "facts", "parameters",
        "require_unique_parameters",
    }
    if set(branch) - allowed:
        raise ResearchError("interpretation candidate contains unsupported fields")
    branch_id = branch.get("id")
    if not isinstance(branch_id, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", branch_id):
        raise ResearchError("interpretation id must be a stable identifier")
    params = branch.get("parameters", {})
    if not isinstance(params, dict) or any(
        not identifier(name) or name in [*inputs, output] for name in params
    ):
        raise ResearchError("interpretation parameters must have distinct names")
    for number in params.values():
        if number is not None and (
            not isinstance(number, str) or not re.fullmatch(r"-?(0|[1-9][0-9]*)", number)
        ):
            raise ResearchError("parameter values must be exact decimal strings or null")
    require_unique = branch.get(
        "require_unique_parameters", [name for name, value in params.items() if value is None]
    )
    if (
        not isinstance(require_unique, list)
        or any(not isinstance(name, str) or name not in params for name in require_unique)
        or len(set(require_unique)) != len(require_unique)
        or any(params[name] is not None for name in require_unique)
    ):
        raise ResearchError("require_unique_parameters must name unresolved parameters")
    normalized = {
        "id": branch_id,
        "inputs": list(inputs),
        "output": output,
        "name": function_name,
        "properties": branch.get("properties"),
        "domain": branch.get("domain", []),
        "facts": branch.get("facts", []),
        "parameters": deepcopy(params),
        "require_unique_parameters": list(require_unique),
    }
    for role in ("properties", "domain", "facts"):
        applications = normalized[role]
        if not isinstance(applications, list) or (role == "properties" and not applications):
            raise ResearchError("each interpretation needs properties and array-valued domain/facts")
        for app in applications:
            if (
                not isinstance(app, dict)
                or set(app) != {"ref", "arguments"}
                or not isinstance(app["ref"], str)
                or app["ref"].count("?") != 2
                or not isinstance(app["arguments"], list)
            ):
                raise ResearchError("a property application requires a declaration ref and arguments")
            for argument in app["arguments"]:
                if (
                    not isinstance(argument, str)
                    or (
                        argument not in [*inputs, output, *params]
                        and not re.fullmatch(r"-?(0|[1-9][0-9]*)", argument)
                    )
                ):
                    raise ResearchError("arguments must name a role/parameter or exact integer")
                if role != "properties" and argument == output:
                    raise ResearchError("domain and facts cannot refer to the output")
                if role == "facts" and argument in inputs:
                    raise ResearchError("parameter facts cannot depend on runtime inputs")
    return normalized


def interpretations_for(raw_input):
    """Read saved autonomous input as branches without modifying its snapshot."""
    inputs = raw_input["inputs"]
    output = raw_input.get("output", "result")
    name = raw_input.get("name", "result_function")
    if "interpretations" in raw_input and "properties" not in raw_input:
        return [
            _validate_interpretation(
                {k: deepcopy(v) for k, v in branch.items() if k not in ("inputs", "output", "name")},
                inputs, output, name,
            )
            for branch in raw_input["interpretations"]
        ]
    # Flat inputs retain the original declaration, including an omitted
    # uniqueness policy, even when an earlier normalizer added a default branch.
    branch = {
        key: deepcopy(raw_input[key])
        for key in ("properties", "domain", "facts", "parameters", "require_unique_parameters")
        if key in raw_input
    }
    return [_validate_interpretation({"id": "default", **branch}, inputs, output, name)]


def prepare_submission(request, base_dir, knowledge_dir):
    if any(
        k in request
        for k in (
            "query",
            "root_input",
            "formal_input",
            "declarations",
            "condition_claims",
        )
    ):
        raise ResearchError(
            "autonomous goals cannot include operations, internal bindings or mathematical ASTs"
        )
    goal, world, value = (
        request.get("goal"),
        request.get("context"),
        request.get("autonomous"),
    )
    if (
        not isinstance(goal, dict)
        or not isinstance(goal.get("question"), str)
        or not goal["question"].strip()
    ):
        raise ResearchError("goal.question is required")
    if not isinstance(world, dict) or not world or not isinstance(value, dict):
        raise ResearchError("context and autonomous must be objects")
    allowed = {
        "inputs",
        "output",
        "parameters",
        "require_unique_parameters",
        "properties",
        "domain",
        "facts",
        "archives",
        "name",
        "interpretations",
        "selected_interpretation",
        "interpretation_delivery",
    }
    if set(value) - allowed:
        raise ResearchError(
            "autonomous accepts properties and facts, not provider or route hints"
        )
    inputs = value.get("inputs")
    output = value.get("output", "result")
    if (
        not isinstance(inputs, list)
        or not inputs
        or any(not identifier(x) for x in inputs)
        or len(set(inputs)) != len(inputs)
    ):
        raise ResearchError("autonomous.inputs must be distinct integer input names")
    if (
        not identifier(output)
        or output in inputs
        or not identifier(value.get("name", "result_function"))
    ):
        raise ResearchError("invalid output or function name")
    if "interpretations" in value:
        delivery = value.get("interpretation_delivery", "common_artifact")
        if delivery not in ("common_artifact", "per_interpretation"):
            raise ResearchError("interpretation_delivery must be common_artifact or per_interpretation")
        if {"properties", "domain", "facts", "parameters", "require_unique_parameters"} & value.keys():
            raise ResearchError("use either one autonomous target or interpretation candidates")
        candidates = value["interpretations"]
        if not isinstance(candidates, list) or len(candidates) < 2:
            raise ResearchError("interpretations must contain at least two candidates")
        normalized = [
            _validate_interpretation(item, inputs, output, value.get("name", "result_function"))
            for item in candidates
        ]
        ids = [item["id"] for item in normalized]
        if len(set(ids)) != len(ids):
            raise ResearchError("interpretation ids must be unique")
        selected = value.get("selected_interpretation")
        if selected is not None and selected not in ids:
            raise ResearchError("selected_interpretation must name a declared candidate")
    else:
        if "interpretation_delivery" in value:
            raise ResearchError("interpretation_delivery requires interpretation candidates")
        if "selected_interpretation" in value:
            raise ResearchError("selected_interpretation requires interpretation candidates")
        normalized = interpretations_for(value)
        selected = None
    evidence = goal.get("acceptable_evidence", ["method_support"])
    if (
        not isinstance(evidence, list)
        or not evidence
        or any(x not in ("method_support", "formal_proof") for x in evidence)
    ):
        raise ResearchError("unsupported evidence requirement")
    files, archives = freeze_sources(
        value.get("archives", []), base_dir, additional_core=("research.mmt",)
    )
    author = author_snapshot(knowledge_dir, files)
    if author:
        files = merge_files(files, author["files"])
    spec = {
        "family": FAMILY,
        "schema": 1,
        "role": "AutonomousGoal",
        "goal": deepcopy(goal),
        "problem_world": deepcopy(world),
        "input": {**deepcopy(value), "interpretations": normalized,
                  "selected_interpretation": selected,
                  **({"interpretation_delivery": delivery} if "interpretations" in value else {})},
        "files": files,
        "archives": archives,
        "obligations": {
            k: "unknown" for k in ("coverage", "consistency", "non_augmentation")
        },
    }
    local = lambda n: {"local_id": n}
    return {k: v for k, v in request.items() if k != "autonomous"} | {
        "declarations": [
            {"local_id": "spec", "kind": "knowledge", "content": spec},
            {
                "local_id": "interpretation",
                "kind": "semantic_relation",
                "relation_type": "operational_definition",
                "explanation": "Explicit property applications define a candidate interpretation of the saved goal.",
                "participants": [
                    {"role": "goal", "ref": local("$goal")},
                    {"role": "spec", "ref": local("spec")},
                ],
            },
        ],
        "root_input": {
            "family": FAMILY,
            "refs": {"spec": local("spec"), "interpretation": local("interpretation")},
            "assumption_refs": [],
        },
    }
