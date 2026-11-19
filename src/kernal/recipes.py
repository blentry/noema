"""Replayable derivations; parameter bindings are proposals, never inherited support."""

from copy import deepcopy

from .semantic_session import digest


def provider_identity(provider):
    source = provider["source"]
    query = source.get("query", {})
    return query.get("function_ref") or source.get("source_ref") or digest(source)


def make_recipe(graph, providers, target, reasons):
    # Equal literals may have different meanings. Slot proposals record their
    # origin and must be rechecked; ambiguous equal parameter values stay fixed.
    by_value = {}
    for name, number in target.get("parameters", {}).items():
        by_value.setdefault(str(number), []).append(name)
    slots = []
    for i, node in enumerate(graph["nodes"]):
        for j, argument in enumerate(node["arguments"]):
            if len(by_value.get(argument["offset"], [])) == 1:
                slots.append(
                    {
                        "node": i,
                        "argument": j,
                        "field": "offset",
                        "parameter": by_value[argument["offset"]][0],
                        "status": "binding_proposal_requires_new_judgment",
                    }
                )
    for field in ("coefficient", "offset"):
        if len(by_value.get(graph["output"][field], [])) == 1:
            slots.append(
                {
                    "node": "output",
                    "field": field,
                    "parameter": by_value[graph["output"][field]][0],
                    "status": "binding_proposal_requires_new_judgment",
                }
            )
    used = {node["provider"] for node in graph["nodes"]}
    return {
        "role": "DerivationRecipe",
        "schema": 1,
        "graph": deepcopy(graph),
        "parameter_slots": slots,
        "providers": {key: deepcopy(providers[key]) for key in used},
        "target_signature": target["signature"],
        "source_names": target["names"],
        "parameters": deepcopy(target.get("parameters", {})),
        "reasons": deepcopy(reasons),
        "obligations": [
            "source_contract",
            "node_applicability",
            "contract_bridge",
            "final_source",
            "goal_acceptance",
        ],
        "basis_type": "method_support",
    }


def rebind(recipe, target):
    if recipe["target_signature"] != target["signature"]:
        return None
    graph = deepcopy(recipe["graph"])
    renaming = dict(zip(recipe.get("source_names", target["names"]), target["names"]))
    for node in graph["nodes"]:
        for argument in node["arguments"]:
            argument["variables"] = [renaming.get(v, v) for v in argument["variables"]]
    graph["output"]["variable"] = renaming.get(
        graph["output"]["variable"], graph["output"]["variable"]
    )
    for slot in recipe["parameter_slots"]:
        if slot["parameter"] not in target["parameters"]:
            return None
        destination = (
            graph["output"]
            if slot["node"] == "output"
            else graph["nodes"][slot["node"]]["arguments"][slot["argument"]]
        )
        destination[slot["field"]] = target["parameters"][slot["parameter"]]
    return graph
