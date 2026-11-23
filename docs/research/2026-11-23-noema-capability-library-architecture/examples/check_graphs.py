"""Replay finite graph and exact-range examples from chapters 02, 04 and 07.

This checks the local structural and same-unit subset using the Python standard
library. Module resolution, general unit conversion and execution need a registry.
"""
from copy import deepcopy
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path


EXAMPLES = Path(__file__).resolve().parent


def interval(value):
    low, high = Fraction(value["min"]), Fraction(value["max"])
    if low > high:
        raise ValueError("reversed_interval")
    return low, high


def covers(supported, requested):
    low, high = interval(supported)
    left, right = interval(requested)
    return low <= left and right <= high


def compatible(source, consumer):
    if source["type"] != consumer["type"]:
        return "incompatible"
    missing = False
    for field in ("subject_ref", "property_ref", "quantity_kind", "role",
                  "frame_ref", "positive_direction"):
        if field in consumer:
            if field not in source:
                missing = True
            elif source[field] != consumer[field]:
                return "incompatible"
    if "unit" in consumer and source.get("unit") != consumer["unit"]:
        # Determining an explicit conversion requires the domain pack.
        missing = True
    if "tolerated_input" in consumer:
        if "possible_output" not in source or source.get("unit") != consumer.get("unit"):
            missing = True
        elif not covers(consumer["tolerated_input"], source["possible_output"]):
            return "incompatible"
    return "underdetermined" if missing else "compatible"


def dependency_graph(recipe):
    nodes = recipe["nodes"]
    predecessors = {node["id"]: set() for node in nodes}
    sources, consumers = {}, {}
    if len(predecessors) != len(nodes):
        raise ValueError("duplicate_node")
    groups = [("$in", recipe["inputs"], sources), ("$out", recipe["outputs"], consumers)]
    for node in nodes:
        names = [port["name"] for port in node["inputs"] + node["outputs"]]
        if len(set(names)) != len(names):
            raise ValueError("duplicate_port")
        groups.extend(((node["id"], node["inputs"], consumers),
                       (node["id"], node["outputs"], sources)))
    for owner, ports, endpoints in groups:
        for port in ports:
            endpoint = owner + "." + port["name"]
            if endpoint in endpoints:
                raise ValueError("duplicate_port")
            endpoints[endpoint] = port

    bound = set()
    for edge in recipe["edges"]:
        start, end = edge["from"], edge["to"]
        if start not in sources or end not in consumers:
            raise ValueError("unknown_endpoint")
        if end in bound:
            raise ValueError("multiple_producers")
        bound.add(end)
        if compatible(sources[start], consumers[end]) == "incompatible":
            raise ValueError("incompatible")
        supplier, recipient = start.split(".")[0], end.split(".")[0]
        if supplier != "$in" and recipient != "$out":
            predecessors[recipient].add(supplier)
    tuple(TopologicalSorter(predecessors).static_order())
    return predecessors, consumers.keys() - bound


def affected_steps(predecessors, changed):
    affected = set(changed)
    for step in TopologicalSorter(predecessors).static_order():
        if predecessors[step] & affected:
            affected.add(step)
    return affected


def with_extra_edge(recipe, start, end):
    result = deepcopy(recipe)
    result["edges"].append({"from": start, "to": end})
    return result


def check():
    recipe = json.loads((EXAMPLES / "recipe/feedback.valid.json").read_text())
    parents, missing = dependency_graph(recipe)
    assert parents == {"design": set(), "simulate": {"design"}} and not missing
    partial = deepcopy(recipe)
    partial["edges"].pop(0)
    assert dependency_graph(partial)[1] == {"design.plant"}

    cyclic = deepcopy(recipe)
    cyclic["nodes"][0]["inputs"].append({"name": "feedback", "direction": "in",
                                         "type": "trajectory_trace"})
    cyclic = with_extra_edge(cyclic, "simulate.trace", "design.feedback")
    try:
        dependency_graph(cyclic)
    except CycleError:
        pass
    else:
        raise AssertionError("cycle accepted")

    negatives = [(recipe["edges"][0]["from"], "design.plant", "multiple_producers"),
                 ("design.missing", "design.plant", "unknown_endpoint"),
                 ("simulate.trace", "design.plant", "incompatible")]
    for start, end, expected in negatives:
        base = partial if expected == "incompatible" else recipe
        try:
            dependency_graph(with_extra_edge(base, start, end))
        except ValueError as error:
            assert str(error) == expected
        else:
            raise AssertionError("invalid binding accepted")

    source = json.loads((EXAMPLES / "port/supply.valid.json").read_text())
    receiver = {k: v for k, v in source.items() if k != "possible_output"}
    receiver.update(direction="in", tolerated_input={"min": "9", "max": "12"})
    assert compatible(source, receiver) == "compatible"
    assert compatible({**source, "possible_output": {"min": "8", "max": "14"}},
                      receiver) == "incompatible"
    assert covers({"min": "10", "max": "40"}, {"min": "20", "max": "30"})
    assert not covers({"min": "10", "max": "40"}, {"min": "5", "max": "30"})

    angle = {"type": "angle_signal", "unit": "rad", "subject_ref": "plant.pole"}
    assert compatible({**angle, "subject_ref": "plant.motor_shaft"}, angle) == "incompatible"
    assert compatible({"type": "angle_signal", "unit": "rad"}, angle) == "underdetermined"

    # Keep an independent build branch when the simulator parameters change.
    requirements = {**parents, "compile": set(), "integration": {"compile", "simulate"}}
    assert affected_steps(requirements, {"simulate"}) == {"simulate", "integration"}
    assert affected_steps(requirements, {"design"}) == {"design", "simulate", "integration"}
    print("PASS graph topology, partial bindings, range, object identity, invalidation")


if __name__ == "__main__":
    check()
