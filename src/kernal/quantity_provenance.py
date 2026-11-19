"""Carry known formation and use dependencies through quantity adaptations."""

from copy import deepcopy

from .semantic_session import digest

LIST_FIELDS = ("training_observation_ids", "training_material_sha256", "formation_refs",
               "material_uses", "evaluation_uses", "provenance_keys")


def merge_provenance(*values):
    result = {"training_observation_ids": [], "training_material_sha256": []}
    for value in values:
        if not isinstance(value, dict):
            continue
        for field in LIST_FIELDS:
            if field not in value:
                continue
            target = result.setdefault(field, [])
            keys = {digest(x) for x in target}
            for item in value[field]:
                if digest(item) not in keys:
                    target.append(deepcopy(item))
                    keys.add(digest(item))
        if value.get("parameter_origin") == "estimated":
            result.update(parameter_origin="estimated", parameter_uncertainty="not_evaluated")
    for field in ("training_observation_ids", "training_material_sha256", "provenance_keys"):
        if field in result:
            result[field] = sorted(set(result[field]))
    return result
