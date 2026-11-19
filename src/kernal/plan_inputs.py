"""Bind immutable, branch-scoped method outputs to subsequent planning operations."""

from .semantic_session import digest
from .state import Ref, ResearchError


def scoped_inputs(data, branch, target, spec_ref):
    inputs = {"target": [{"ref": spec_ref.json(), "value": target}]}
    if target.get("parameter_solution"):
        inputs["parameter_bindings"] = [{
            "ref": spec_ref.json(), "value": target["parameter_solution"],
        }]
    if data["recipes"]:
        inputs["saved_recipe"] = [{"ref": item["ref"]} for item in data["recipes"]]
    if data["providers"] or data["author"] or target.get("source_paths"):
        inputs["provider_contract"] = [{"ref": spec_ref.json(), "corpus": data["corpus_key"]}]
    for candidate in data["candidates"]:
        content = candidate["content"]
        if content.get("interpretation_id", "default") != branch:
            continue
        if content["assessment"] == "conditional":
            inputs.setdefault("conditional_candidate", []).append({
                "ref": candidate["ref"], "value": content,
                "evidence_refs": candidate["evidence_refs"],
            })
    for item in data["products"]:
        product = item["content"]
        if product["interpretation_id"] == branch and product["target_key"] == digest(target):
            inputs.setdefault(product["product_type"], []).append({
                "ref": item["ref"], "value": product["value"],
                "evidence_refs": item["evidence_refs"],
            })
    return inputs


def input_refs(bindings):
    return {
        role: [item["ref"] for item in values]
        for role, values in bindings.items()
    }


def verify_proposals(request, outcome, method):
    spec = request.contents.get("spec", {})
    contract = spec.get("route_operation")
    if not contract:
        return
    if outcome.contribution == "answered":
        raise ResearchError("a planning operation cannot accept its own candidate")
    for declaration in outcome.declarations:
        content = declaration.get("content", {})
        if not isinstance(content, dict):
            continue
        role = content.get("role")
        if role == "PlanGeneration":
            raise ResearchError("only the coordinator can publish a plan")
        if role not in {"PlanningResult", "ResearchCandidate"}:
            continue
        if (content.get("root_problem_ref") != request.root_problem_ref.json()
                or content.get("route_problem_ref") != request.problem_ref.json()
                or content.get("interpretation_id", "default") != spec["interpretation_id"]
                or content.get("schema") != 1):
            raise ResearchError("planning result changed its scope")
        if declaration.get("local_id") not in outcome.result_names or not outcome.evidence_names:
            raise ResearchError("a planning result requires a contribution with evidence")
        if role == "ResearchCandidate":
            if "candidate" not in contract["produces"] or not outcome.judgment_names:
                raise ResearchError("undeclared candidate or missing candidate judgment")
            if content.get("assessment") not in {"conditional", "supported"}:
                raise ResearchError("invalid candidate assessment")
        else:
            checker = getattr(method, "check_planning_result", None)
            if (content.get("product_type") not in contract["produces"]
                    or content.get("target_key") != digest(spec["target"])
                    or content.get("input_refs") != input_refs(request.contents["planning_inputs"])
                    or request.condition_refs or content.get("open_conditions")
                    or "value" not in content or not callable(checker)
                    or checker(request, content) is not True):
                raise ResearchError("planning product lacks checked, scoped support")


def consumption_links(request, outcome):
    bindings = request.contents.get("planning_inputs")
    if bindings is None:
        return [], []
    declarations, imports = [], []
    for role, values in bindings.items():
        for index, item in enumerate(values):
            source = Ref(**item["ref"])
            imports.append(source)
            declarations.append({
                "local_id": f"plan_input_{role}_{index}", "kind": "process_link",
                "relation_type": "planning_input", "explanation": "Bound input of this method invocation.",
                "participants": [{"role": "input", "ref": source.json()},
                                 {"role": "consumer", "ref": request.problem_ref.json()}],
                "basis_refs": [{"local_id": name} for name in outcome.evidence_names],
                "content": {"input_role": role, "interpretation_id": request.contents["spec"]["interpretation_id"]},
            })
    return declarations, imports
