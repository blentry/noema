"""Finite comparisons over ordinary, independently checked engineering questions."""

from copy import deepcopy
from itertools import product
from math import isfinite
import re

from pyoxigraph import NamedNode

from . import context
from .knowledge import n
from .material_values import at


def _fields(value, required, optional=()):
    if not isinstance(value, dict) or not required <= value.keys() <= required.union(optional):
        raise ValueError(
            f"Expected study fields {sorted(required)} and optional {sorted(optional)}"
        )


def _names(values):
    if not isinstance(values, list) or len({NamedNode(v) for v in values}) != len(values):
        raise ValueError("Expected distinct position IRIs")
    return values


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _facts(values):
    if isinstance(values, dict):
        values = [{"concept": k, "value": v} for k, v in values.items()]
    if not isinstance(values, list):
        raise ValueError("Expected facts for each study position")
    result = {}
    for item in values:
        if not isinstance(item, dict) or "concept" not in item:
            raise ValueError("Each study fact requires a concept")
        concept = NamedNode(item["concept"]).value
        key = NamedNode(item.get("name", concept)).value
        if key in result or item.get("parameter"):
            raise ValueError(f"Expected distinct fixed study facts at {key}")
        if "execution" in item or "key" in item:
            if "value" in item or not all(item.get(k) for k in ("execution", "key")):
                raise ValueError("A historical study input requires one execution and key")
        elif item.get("value") is None:
            raise ValueError(f"Missing study fact at {key}")
        result[key] = item
    return result


def _design(study):
    _fields(study, {"choice", "scenarios", "options", "metrics"}, {"limit", "depends_on"})
    choice = NamedNode(study["choice"]).value
    depends = _names(study.get("depends_on", []))
    for group in ("scenarios", "options", "metrics"):
        if not isinstance(study[group], list) or not study[group]:
            raise ValueError(f"Expected named {group}")
        _names([item["name"] for item in study[group]])
    limit = study.get("limit", 3)
    if type(limit) is not int or not 0 < len(study["options"]) <= limit:
        raise ValueError("Comparison exceeds option limit (default: baseline plus two)")
    for metric in study["metrics"]:
        _fields(metric, {"name", "output", "pointer", "unitCode"}, {"min", "max"})
        NamedNode(metric["output"])
        if not isinstance(metric["unitCode"], str) or not metric["unitCode"].strip():
            raise ValueError("Expected a unitCode for every measure")
        if (
            not isinstance(metric["pointer"], str)
            or (metric["pointer"] and not metric["pointer"].startswith("/"))
            or re.search(r"~(?![01])", metric["pointer"])
        ):
            raise ValueError("Expected a metric JSON pointer")
        if any(not _number(metric[k]) for k in {"min", "max"} & metric.keys()) or (
            "min" in metric and "max" in metric and metric["min"] > metric["max"]
        ):
            raise ValueError("Invalid metric bounds")
    cases, options, concepts = {}, {}, {}
    for case in study["scenarios"]:
        _fields(case, {"name", "given"}, {"available"})
        facts = _facts(case["given"])
        available = _names(case.get("available", []))
        if not set(depends) <= set(available) <= facts.keys() or any(
            "value" not in facts[k] for k in available
        ):
            raise ValueError("A choice may only depend on observations available at decision time")
        for key in depends:
            contract = {k: v for k, v in facts[key].items() if k not in ("name", "source", "value")}
            if concepts.setdefault(key, contract) != contract:
                raise ValueError(f"Observation contract changes across scenarios at {key}")
        # Neither the scenario identity nor a later outcome distinguishes observations.
        observation = context.digest({key: facts[key]["value"] for key in depends})
        cases[case["name"]] = facts, observation
    for option in study["options"]:
        _fields(option, {"name", "given"})
        facts = _facts(option["given"])
        if facts.keys() != {choice} or any(choice in row for row, _ in cases.values()):
            raise ValueError("A single named choice must be fixed independently of the scenarios")
        options[option["name"]] = facts[choice]
    if len({o["concept"] for o in options.values()}) != 1:
        raise ValueError("Alternatives must bind the same choice concept")
    return cases, options


def _cells(study, cases, options):
    digest = context.digest(study)
    for index, (scenario, option) in enumerate(product(cases, options)):
        facts = {**cases[scenario][0], study["choice"]: options[option]}
        bindings = {
            key: {k: f[k] for k in ("concept", "value", "execution", "key") if k in f}
            for key, f in facts.items()
        }
        yield {
            "digest": digest,
            "choice": study["choice"],
            "index": index,
            "scenario": scenario,
            "option": option,
            "bindings": context.digest(bindings),
            "positions": sorted(bindings),
            "outputs": sorted({m["output"] for m in study["metrics"]}),
        }


def check_bindings(goal, proofs, goals):
    """Every measured result must actually use the named choice, including its exact source."""
    cell = context.read_json(goal, "study", {})
    root = context.root(goal)
    values = context.read_json(goal, "inputValues", {})
    bindings = {}
    for port in goal.values(root, n("availablePort")):
        if not goal.values(port, n("concept")):
            continue
        (concept,) = goal.iris(port, n("concept"))
        key = next(iter(goal.iris(port, n("dataKey"))), concept).value
        if key not in cell["positions"]:
            continue
        if key in values and not values[key]["parameter"]:
            bindings[key] = {"concept": concept.value, "value": values[key]["value"]}
        elif source := goal.iris(port, n("fromExecution")):
            bindings[key] = {
                "concept": concept.value,
                "execution": source[0].value,
                "key": goal.iris(port, n("fromKey"))[0].value,
            }
    if context.digest(bindings) != cell["bindings"]:
        return {"reason": "changed_study_binding", "scenario": cell["scenario"]}
    for output in goals:
        if output["goal_key"] not in cell.get("outputs", ()):
            continue
        seen = set()
        pending = [output]
        while pending:
            wire = pending.pop()
            if "position" not in wire:
                if wire["data_key"] == cell["choice"]:
                    break
            elif wire["position"] not in seen:
                seen.add(wire["position"])
                pending.extend(proofs[wire["position"]]["inputs"])
        else:
            return {"reason": "unused_study_choice", "output": output["goal_key"]}


def _targets(p):
    wanted = p.get("want", p.get("requires", []))
    positions = {}
    for item in wanted:
        port = {"concept": item} if isinstance(item, str) else deepcopy(item)
        key = port.get("name", port.get("concept"))
        if not key or key in positions:
            raise ValueError("Study outputs require distinct named concepts")
        positions[key] = port
    for metric in p["study"]["metrics"]:
        port = positions.get(metric["output"])
        if port is None:
            raise ValueError(f"Unknown study output {metric['output']}")
        port["requireActivity"] = True
        pointer = metric["pointer"]
        target = port
        if pointer:
            fields = port.setdefault("fields", [])
            target = next((field for field in fields if field["pointer"] == pointer), None)
            if target is None:
                target = {"pointer": pointer}
                fields.append(target)
        unit = metric["unitCode"]
        if target.setdefault("unitCode", unit) != unit:
            raise ValueError(f"Incompatible units for {pointer}")
    return list(positions.values())


def expand(p):
    """Prepare ordinary goals. Only explicit facts enter a component's input bindings."""
    study = p["study"]
    cases, options = _design(study)
    if "requires" in p and "want" in p:
        raise ValueError("Specify want or requires once")
    common = _facts(p.get("given", {}))
    available = _facts(p.get("available", []))
    if common.keys() & available.keys():
        raise ValueError("Duplicate common facts")
    common.update(available)
    goals = _targets(p)
    base = {k: v for k, v in p.items() if k not in {"study", "requires", "available"}}
    tasks = []
    for cell in _cells(study, cases, options):
        scenario, _ = cases[cell["scenario"]]
        if common.keys() & (scenario.keys() | {study["choice"]}):
            raise ValueError("Scenario and choice positions cannot overwrite common facts")
        supplied = [*common.values(), *scenario.values(), options[cell["option"]]]
        tasks.append(
            deepcopy(
                {
                    **base,
                    "request": f"{p['request']}/study/{cell['index']}",
                    "study_context": cell,
                    "want": goals,
                    "given": supplied,
                }
            )
        )
    return tasks


def _measure(study, cell, summary, bounded):
    row = {**cell, "verdict": "unknown", "measurements": {}}
    if summary is None:
        return {**row, "reason": "not_run"}
    if summary.get("study_context") != cell:
        raise ValueError("The checked study row does not belong to this option and scenario")
    row.update(plans=summary["plans"], executions=summary["executions"])
    if (
        summary["status"] != "completed"
        or summary.get("accepted") is not True
        or not row["executions"]
        or not row["plans"]
        or summary.get("conditions")
        or summary.get("unverified")
    ):
        return {**row, "reason": "unchecked"}
    passed = True
    for metric in study["metrics"]:
        try:
            value = at(summary["outputs"][metric["output"]], metric["pointer"])
        except (KeyError, ValueError):
            return {**row, "reason": "missing_metric"}
        if not _number(value):
            return {**row, "reason": "invalid_metric"}
        meets = metric.get("min", value) <= value <= metric.get("max", value)
        row["measurements"][metric["name"]] = {
            "value": value,
            "unitCode": metric["unitCode"],
            "meets": meets if {"min", "max"} & metric.keys() else None,
        }
        passed &= meets
    row["verdict"] = ("pass" if passed else "fail") if bounded else None
    return row


def compare(study, rows):
    """Quantify only over the named finite domain. Never rank competing objectives."""
    cases, options = _design(study)
    if len(rows) > len(cases) * len(options):
        raise ValueError("Too many study results")
    bounded = any({"min", "max"} & metric.keys() for metric in study["metrics"])
    table = [
        _measure(study, cell, rows[i] if i < len(rows) else None, bounded)
        for i, cell in enumerate(_cells(study, cases, options))
    ]
    for key in ("executions", "plans"):
        used = [ref for row in table if row["verdict"] != "unknown" for ref in row[key]]
        if len(set(used)) != len(used):
            raise ValueError(f"Repeated {key} cannot stand for independent study cells")
    remaining = [r["index"] for r in table if r["verdict"] == "unknown"]
    passing = {(r["scenario"], r["option"]) for r in table if r["verdict"] == "pass"}

    def quantify(partition):
        witnesses = [
            {
                "scenarios": group,
                "choices": [
                    option for option in options if all((case, option) in passing for case in group)
                ],
            }
            for group in partition
        ]
        verdict = None
        if remaining:
            verdict = "unknown"
        elif bounded:
            verdict = "pass" if all(w["choices"] for w in witnesses) else "fail"
        return {"verdict": verdict, "groups": witnesses}

    observed = {}
    for scenario, (_, observation) in cases.items():
        observed.setdefault(observation, []).append(scenario)
    adjustable = quantify(observed.values())
    return {
        "choice": study["choice"],
        "complete": not remaining,
        "remaining": remaining,
        "verdict": adjustable["verdict"],
        "rows": table,
        "shared": quantify([list(cases)]),
        "per_scenario": quantify([[s] for s in cases]),
        "adjustable": adjustable,
        "depends_on": study.get("depends_on", []),
    }


def check(study, rows, comparison):
    """Recompute every cell, including plan identity and the information partition."""
    if context.digest(compare(study, rows)) != context.digest(comparison):
        raise ValueError("Study result differs from its checked rows")
    return True
