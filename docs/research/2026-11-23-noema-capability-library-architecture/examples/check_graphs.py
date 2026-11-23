"""Replay candidate-subgraph topology, gap, and derivation-embedding checks."""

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
    want_low, want_high = interval(requested)
    return low <= want_low and want_high <= high


SEMANTIC_FIELDS = (
    "type",
    "subject_ref",
    "property_ref",
    "quantity_kind",
    "role",
    "unit",
    "frame_ref",
    "positive_direction",
    "environment_ref",
    "protocol_ref",
    "geometry_ref",
    "resource",
    "tolerance_ref",
    "sampling_period_s",
)


def compatible(source, consumer):
    if source["direction"] != "out" or consumer["direction"] != "in":
        return "interface_mismatch"
    unresolved = False
    for name in SEMANTIC_FIELDS:
        if name in consumer:
            if name not in source:
                unresolved = True
            elif source[name] != consumer[name]:
                return "interface_mismatch"
    if "possible_output" in source or "tolerated_input" in consumer:
        if "possible_output" not in source or "tolerated_input" not in consumer:
            unresolved = True
        elif not covers(consumer["tolerated_input"], source["possible_output"]):
            return "interface_mismatch"
    return "underdetermined" if unresolved else "compatible"


def _interval_subtype(left, right, *, outputs):
    """Check a sufficient same-unit interval relation for the finite fixture."""
    if "unit" in left or "unit" in right:
        if left.get("unit") != right.get("unit"):
            return False
    field = "possible_output" if outputs else "tolerated_input"
    if field not in left and field not in right:
        return True
    if field not in left or field not in right:
        return False
    left_low, left_high = interval(left[field])
    right_low, right_high = interval(right[field])
    return right_low <= left_low and left_high <= right_high


def port_subtype(left, right, *, outputs):
    if left.get("direction") != right.get("direction"):
        return False
    if any(left.get(name) != right[name] for name in SEMANTIC_FIELDS if name in right):
        return False
    if outputs:
        # A derivation's promised output is no broader than the need allows.
        return _interval_subtype(left, right, outputs=True)
    # The need accepts a subset of inputs accepted by the derivation.
    return _interval_subtype(left, right, outputs=False)


def _named_ports(ports):
    return {item["name"]: item["port"] if "port" in item else item for item in ports}


def boundary_subtype(left, right, *, outputs):
    """Require a real named port mapping and the stated variance relation."""
    left_ports, right_ports = _named_ports(left), _named_ports(right)
    # Every required name needs exactly one provider. Extra supplied inputs or
    # produced outputs do not invalidate an otherwise complete binding.
    if len(left_ports) != len(left) or len(right_ports) != len(right):
        return False
    if outputs and not right_ports:
        return False
    return all(
        name in left_ports
        and port_subtype(left_ports[name], requirement, outputs=outputs)
        for name, requirement in right_ports.items()
    )


def _judgment_valid(reference, current_snapshot, judgments):
    record = judgments.get(reference)
    return bool(
        record
        and record.get("verdict") == "pass"
        and record.get("valid_snapshot") == current_snapshot
    )


def embed(derivation, need, current_snapshot, assumption_states, judgments):
    """Return embedded, interface_mismatch, or guarantee_shortfall with a reason."""
    if derivation.get("status") != "checked":
        return "guarantee_shortfall", "derivation_not_checked"
    boundary = derivation["boundary"]
    if not boundary_subtype(
        need.get("inputs", []), boundary.get("inputs", []), outputs=False
    ):
        return "interface_mismatch", "input_boundary"
    if not boundary_subtype(
        boundary.get("outputs", []), need.get("outputs", []), outputs=True
    ):
        return "interface_mismatch", "output_boundary"
    all_assumptions = set(derivation.get("assumptions", []))
    for node in derivation["nodes"]:
        all_assumptions.update(node.get("assumptions", []))
    if not all_assumptions or any(
        assumption_states.get(item) != current_snapshot for item in all_assumptions
    ):
        return "guarantee_shortfall", "assumption_not_discharged"
    all_judgments = set(derivation.get("judgments", []))
    for node in derivation["nodes"]:
        all_judgments.update(node.get("judgments", []))
    if not all_judgments or any(
        not _judgment_valid(item, current_snapshot, judgments) for item in all_judgments
    ):
        return "guarantee_shortfall", "judgment_not_valid"
    required_claims = set(need.get("required_claims", []))
    covered_claims = set().union(
        *(
            set(judgments[item].get("covers_claims", []))
            for item in derivation.get("judgments", [])
        )
    )
    if not required_claims or not required_claims <= covered_claims:
        return "guarantee_shortfall", "required_claim_not_covered"
    return "embedded", "boundary_and_evidence_valid"


def gap_for_unbound(
    port,
    *,
    scope_complete,
    producer_exists=False,
    adapter_exists=False,
    derivation_embeds=False,
    material_missing=False,
    handoff=False,
    ambiguous=False,
    guarantee_sufficient=True,
):
    if handoff:
        return {"kind": "missing_material", "fulfillment": "handoff"}
    if ambiguous:
        return {"kind": "ambiguity", "fulfillment": "subgoal"}
    if material_missing and producer_exists:
        return {"kind": "missing_material", "fulfillment": "material"}
    if (
        producer_exists or adapter_exists or derivation_embeds
    ) and not guarantee_sufficient:
        return {"kind": "guarantee_shortfall", "fulfillment": "subgoal"}
    if producer_exists or adapter_exists or derivation_embeds:
        return None
    if not scope_complete:
        return {
            "kind": "budget_shortfall",
            "fulfillment": "auto",
            "next_action": "more_search",
        }
    return {"kind": "missing_capability", "fulfillment": "subgoal"}


def graph(candidate, *, scope_complete=True):
    nodes = candidate["nodes"]
    by_id = {n["id"]: n for n in nodes}
    if len(by_id) != len(nodes):
        raise ValueError("duplicate_node")
    if any(n["kind"] not in {"capability", "subgoal"} for n in nodes):
        raise ValueError("unknown_node_kind")
    sources, consumers = {}, {}
    predecessors = {node_id: set() for node_id in by_id}
    for port in candidate["inputs"]:
        sources["$in." + port["name"]] = port
    for port in candidate["outputs"]:
        consumers["$out." + port["name"]] = port
    for node in nodes:
        for port in node["inputs"]:
            endpoint = node["id"] + "." + port["name"]
            if endpoint in consumers:
                raise ValueError("duplicate_input")
            consumers[endpoint] = port
        for port in node["outputs"]:
            endpoint = node["id"] + "." + port["name"]
            if endpoint in sources:
                raise ValueError("duplicate_output")
            sources[endpoint] = port
    bound = set()
    for edge in candidate["edges"]:
        start, end = edge["from"], edge["to"]
        if start not in sources or end not in consumers:
            raise ValueError("unknown_endpoint")
        if end in bound:
            raise ValueError("multiple_producers")
        bound.add(end)
        provider, recipient = start.split(".", 1)[0], end.split(".", 1)[0]
        if provider == "$in":
            result = compatible({**sources[start], "direction": "out"}, consumers[end])
        elif recipient == "$out":
            result = (
                "compatible"
                if port_subtype(sources[start], consumers[end], outputs=True)
                else "interface_mismatch"
            )
        else:
            result = compatible(sources[start], consumers[end])
        if result == "interface_mismatch":
            raise ValueError("incompatible")
        if provider not in {"$in"} and recipient not in {"$out"}:
            predecessors[recipient].add(provider)
    # A repeated subgoal is one node. Edges between plan nodes must remain acyclic.
    try:
        order = tuple(TopologicalSorter(predecessors).static_order())
    except CycleError:
        raise ValueError("cycle_outside_repeat_boundary")
    unbound = []
    gaps = []
    for node in nodes:
        for port in node["inputs"]:
            endpoint = node["id"] + "." + port["name"]
            if endpoint not in bound:
                unbound.append(endpoint)
                gap = gap_for_unbound(
                    port,
                    scope_complete=scope_complete,
                    handoff=bool(node.get("handoff")),
                )
                if gap is not None:
                    gaps.append({"endpoint": endpoint, **gap})
    for port in candidate["outputs"]:
        endpoint = "$out." + port["name"]
        if endpoint not in bound:
            unbound.append(endpoint)
            gap = gap_for_unbound(port, scope_complete=scope_complete)
            if gap is not None:
                gaps.append({"endpoint": endpoint, **gap})
    return predecessors, order, unbound, gaps


def affected_steps(predecessors, changed):
    affected = set(changed)
    for step in TopologicalSorter(predecessors).static_order():
        if predecessors[step] & affected:
            affected.add(step)
    return affected


def check():
    candidate = json.loads((EXAMPLES / "candidate/feedback.valid.json").read_text())
    parents, order, unbound, gaps = graph(candidate)
    assert parents == {"design": set(), "simulate": {"design"}}
    assert order == ("design", "simulate")
    assert not unbound and not gaps
    partial = deepcopy(candidate)
    partial["edges"] = [
        edge
        for edge in partial["edges"]
        if edge["to"] not in {"design.plant", "simulate.plant"}
    ]
    partial["inputs"] = [port for port in partial["inputs"] if port["name"] != "plant"]
    missing = graph(partial)[2]
    assert set(missing) == {"design.plant", "simulate.plant"}
    assert graph(partial, scope_complete=True)[3][0]["kind"] == "missing_capability"
    assert graph(partial, scope_complete=False)[3][0]["kind"] == "budget_shortfall"

    # A missing local input for an externally handled subgoal becomes a handoff gap.
    handoff = json.loads((EXAMPLES / "candidate/pcb-layout.valid.json").read_text())
    handoff["edges"] = [
        edge for edge in handoff["edges"] if edge["to"] != "place.netlist"
    ]
    assert graph(handoff)[3][0]["fulfillment"] == "handoff"
    assert graph(handoff)[3][0]["kind"] == "missing_material"

    cyclic = deepcopy(candidate)
    cycle_node = {
        "id": "cycle",
        "kind": "subgoal",
        "inputs": [{"name": "trace", "direction": "in", "type": "trajectory_trace"}],
        "outputs": [{"name": "control", "direction": "out", "type": "control_law"}],
        "goal": {
            "target": "Close the sample dependency cycle.",
            "outputs": [{"name": "control", "direction": "out", "type": "control_law"}],
            "acceptance": candidate["acceptance"],
        },
    }
    cyclic["nodes"].append(cycle_node)
    simulate = next(node for node in cyclic["nodes"] if node["id"] == "simulate")
    simulate["inputs"].append(
        {"name": "feedback", "direction": "in", "type": "control_law"}
    )
    cyclic["edges"].extend(
        [
            {"from": "simulate.trace", "to": "cycle.trace", "reason": "reuse"},
            {"from": "cycle.control", "to": "simulate.feedback", "reason": "reuse"},
        ]
    )
    try:
        graph(cyclic)
    except ValueError as error:
        assert str(error) == "cycle_outside_repeat_boundary"
    else:
        raise AssertionError("cycle accepted")

    supply = json.loads((EXAMPLES / "port/supply.valid.json").read_text())
    receiver = {k: v for k, v in supply.items() if k != "possible_output"}
    receiver.update(direction="in", tolerated_input={"min": "9", "max": "12"})
    assert compatible(supply, receiver) == "compatible"
    assert (
        compatible({**supply, "possible_output": {"min": "8", "max": "14"}}, receiver)
        == "interface_mismatch"
    )
    angle_source = {
        "direction": "out",
        "type": "angle_signal",
        "unit": "rad",
        "subject_ref": "plant.pole",
    }
    angle_receiver = {
        "direction": "in",
        "type": "angle_signal",
        "unit": "rad",
        "subject_ref": "plant.pole",
    }
    assert (
        compatible({**angle_source, "subject_ref": "plant.motor_shaft"}, angle_receiver)
        == "interface_mismatch"
    )
    assert (
        compatible(
            {"direction": "out", "type": "angle_signal", "unit": "rad"}, angle_receiver
        )
        == "underdetermined"
    )

    # The input need must remain a real named port, and its accepted interval
    # must be within the derivation's accepted input boundary.
    broad_input = {
        "name": "plant",
        "direction": "in",
        "type": "voltage",
        "unit": "V",
        "quantity_kind": "voltage",
        "tolerated_input": {"min": "0", "max": "20"},
    }
    narrow_input = {**broad_input, "tolerated_input": {"min": "9", "max": "12"}}
    assert port_subtype(narrow_input, broad_input, outputs=False)
    assert not port_subtype(broad_input, narrow_input, outputs=False)
    narrow_output = {
        "name": "supply",
        "direction": "out",
        "type": "voltage",
        "unit": "V",
        "quantity_kind": "voltage",
        "possible_output": {"min": "10", "max": "11"},
    }
    broad_output = {**narrow_output, "possible_output": {"min": "9", "max": "12"}}
    assert port_subtype(narrow_output, broad_output, outputs=True)
    assert not port_subtype(broad_output, narrow_output, outputs=True)

    deriv = json.loads((EXAMPLES / "derivation/lqr.derivation.json").read_text())
    current_snapshot = deriv["snapshot"]
    need = {
        "inputs": [
            {"name": p["name"], **p["port"]} for p in deriv["boundary"]["inputs"]
        ],
        "outputs": [
            {"name": p["name"], **p["port"]} for p in deriv["boundary"]["outputs"]
        ],
        "required_claims": ["claim.cartpole.stability"],
    }
    assumption_states = {
        assumption: current_snapshot
        for node in deriv["nodes"]
        for assumption in node["assumptions"]
    }
    assumption_states.update(
        {assumption: current_snapshot for assumption in deriv["assumptions"]}
    )
    judgments = {
        judgment: {
            "verdict": "pass",
            "valid_snapshot": current_snapshot,
            "covers_claims": [],
        }
        for node in deriv["nodes"]
        for judgment in node["judgments"]
    }
    judgments.update(
        {
            judgment: {
                "verdict": "pass",
                "valid_snapshot": current_snapshot,
                "covers_claims": ["claim.cartpole.stability"],
            }
            for judgment in deriv["judgments"]
        }
    )
    assert (
        embed(deriv, need, current_snapshot, assumption_states, judgments)[0]
        == "embedded"
    )

    # The three-node derivation is reusable in a new acceptance run for the same
    # cart-pole boundary, but its proof does not silently transfer to a line car.
    replay_need = deepcopy(need)
    assert (
        embed(deriv, replay_need, current_snapshot, assumption_states, judgments)[0]
        == "embedded"
    )
    car_need = deepcopy(need)
    car_need["inputs"][0]["subject_ref"] = "line_car"
    assert embed(deriv, car_need, current_snapshot, assumption_states, judgments) == (
        "interface_mismatch",
        "input_boundary",
    )
    missing_inputs = deepcopy(need)
    missing_inputs["inputs"] = []
    assert (
        embed(deriv, missing_inputs, current_snapshot, assumption_states, judgments)[0]
        == "interface_mismatch"
    )
    incomplete_need = deepcopy(need)
    incomplete_need["outputs"].append(
        {"name": "extra", "direction": "out", "type": "sample"}
    )
    assert (
        embed(deriv, incomplete_need, current_snapshot, assumption_states, judgments)[0]
        == "interface_mismatch"
    )
    incomplete_supply = deepcopy(deriv)
    incomplete_supply["boundary"]["inputs"].append(
        {"name": "scale", "port": {"name": "scale", "direction": "in", "type": "gain"}}
    )
    assert (
        embed(incomplete_supply, need, current_snapshot, assumption_states, judgments)[
            0
        ]
        == "interface_mismatch"
    )
    stale_judgments = deepcopy(judgments)
    stale_judgments[deriv["nodes"][1]["judgments"][0]]["valid_snapshot"] = (
        "sha256:" + "f" * 64
    )
    assert embed(deriv, need, current_snapshot, assumption_states, stale_judgments) == (
        "guarantee_shortfall",
        "judgment_not_valid",
    )
    unresolved = deepcopy(assumption_states)
    unresolved.pop(deriv["nodes"][2]["assumptions"][0])
    assert embed(deriv, need, current_snapshot, unresolved, judgments) == (
        "guarantee_shortfall",
        "assumption_not_discharged",
    )
    new_claim = deepcopy(need)
    new_claim["required_claims"] = ["claim.line_car.tracking"]
    assert embed(deriv, new_claim, current_snapshot, assumption_states, judgments) == (
        "guarantee_shortfall",
        "required_claim_not_covered",
    )
    unchecked = deepcopy(deriv)
    unchecked["status"] = "unchecked"
    assert embed(unchecked, need, current_snapshot, assumption_states, judgments) == (
        "guarantee_shortfall",
        "derivation_not_checked",
    )

    probe = {"name": "sensor_calibration", "direction": "in", "type": "calibration"}
    assert gap_for_unbound(probe, scope_complete=True) == {
        "kind": "missing_capability",
        "fulfillment": "subgoal",
    }
    assert gap_for_unbound(probe, scope_complete=False)["kind"] == "budget_shortfall"
    assert gap_for_unbound(probe, scope_complete=True, adapter_exists=True) is None
    assert (
        gap_for_unbound(
            probe, scope_complete=True, producer_exists=True, material_missing=True
        )["kind"]
        == "missing_material"
    )
    assert gap_for_unbound(probe, scope_complete=True, producer_exists=True) is None
    assert gap_for_unbound(probe, scope_complete=True, handoff=True) == {
        "kind": "missing_material",
        "fulfillment": "handoff",
    }
    assert (
        gap_for_unbound(
            probe, scope_complete=True, producer_exists=True, ambiguous=True
        )["kind"]
        == "ambiguity"
    )
    assert (
        gap_for_unbound(
            probe,
            scope_complete=True,
            derivation_embeds=True,
            guarantee_sufficient=False,
        )["kind"]
        == "guarantee_shortfall"
    )
    predecessor = {
        "design": set(),
        "simulate": {"design"},
        "compile": set(),
        "integration": {"simulate", "compile"},
    }
    assert affected_steps(predecessor, {"simulate"}) == {"simulate", "integration"}
    print(
        "PASS candidate topology, complete/incomplete gap attribution, handoff, adapter and ambiguity cases, checked three-node derivation reuse, semantic cross-project mismatch, current-snapshot assumptions/judgments, required-claim coverage, port variance, and invalidation"
    )


if __name__ == "__main__":
    check()
