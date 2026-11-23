"""Fixture oracle for finite exact type reachability in two software projects."""

from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import sys
import sys


HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "examples"))
from check_graphs import embed

sys.path.insert(0, str(HERE.parents[1] / "examples"))
from check_graphs import embed


def snapshot(modules):
    canonical = json.dumps(modules, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + sha256(canonical).hexdigest()


def binding(project, module, catalog):
    """Content-address the step and its bound fixture material or producer inputs."""
    provider = next(item for item in catalog if item["id"] == module)
    inputs = {name: f"{project}/{name}" for name in provider["inputs"]}
    return snapshot({"module": provider, "input_refs": inputs})


def reachable(modules, materials, goal, expansion_limit):
    """Keep one witness per ground output. The fixture has no alternative producers."""
    outputs = {material: frozenset() for material in materials}
    pending = deque(modules)
    checked = 0
    while pending:
        before = len(outputs)
        for _ in range(len(pending)):
            if checked >= expansion_limit:
                return "unknown", outputs
            checked += 1
            module = pending.popleft()
            if set(module["inputs"]) <= outputs.keys():
                upstream = frozenset().union(
                    *(outputs[name] for name in module["inputs"])
                )
                outputs[module["output"]] = upstream | {module["id"]}
                if goal in outputs:
                    return "planned", outputs
            else:
                pending.append(module)
        if len(outputs) == before:
            break
    return "blocked", outputs


def main():
    seed = json.loads((HERE / "seed.json").read_text())
    goal_contract = json.loads(
        (HERE / "../../examples/goal/line-tracking.valid.json").read_text()
    )
    tolerance = float(goal_contract["acceptance"][0]["parameters"]["max_abs_m"])
    elapsed_period = goal_contract["acceptance"][0]["parameters"]["interval_s"]
    assert elapsed_period == ["3", "5"]
    baseline = seed["modules"]
    extended = [*baseline, seed["addition"]]
    assert len({module["output"] for module in extended}) == len(extended)
    assert snapshot(baseline) != snapshot(extended)
    first, second = seed["first_project"], seed["second_project"]
    pendulum_materials = seed["shared_materials"] + first["materials"]
    car_materials = seed["shared_materials"] + second["materials"]
    complete_materials = car_materials + [seed["missing_reviewed_material"]]
    first_status, first_outputs = reachable(
        baseline, pendulum_materials, first["goal"], 100
    )
    assert first_status == "planned"

    # A three-node cart-pole derivation can be embedded in another task with
    # the same interface and claim. Its checked judgments do not transfer to a
    # different physical subject or a new tracking claim.
    derivation = json.loads(
        (HERE.parents[1] / "examples/derivation/lqr.derivation.json").read_text()
    )
    assert seed["registered_derivations"] == [derivation["id"]]
    current_snapshot = derivation["snapshot"]
    need = {
        "inputs": [
            {"name": port["name"], **port["port"]}
            for port in derivation["boundary"]["inputs"]
        ],
        "outputs": [
            {"name": port["name"], **port["port"]}
            for port in derivation["boundary"]["outputs"]
        ],
        "required_claims": ["claim.cartpole.stability"],
    }
    assumptions = {
        assumption: current_snapshot
        for node in derivation["nodes"]
        for assumption in node["assumptions"]
    }
    assumptions.update(
        {assumption: current_snapshot for assumption in derivation["assumptions"]}
    )
    judgments = {
        judgment: {
            "verdict": "pass",
            "valid_snapshot": current_snapshot,
            "covers_claims": [],
        }
        for node in derivation["nodes"]
        for judgment in node["judgments"]
    }
    judgments.update(
        {
            judgment: {
                "verdict": "pass",
                "valid_snapshot": current_snapshot,
                "covers_claims": ["claim.cartpole.stability"],
            }
            for judgment in derivation["judgments"]
        }
    )
    assert len(derivation["nodes"]) == 3
    assert (
        embed(derivation, need, current_snapshot, assumptions, judgments)[0]
        == "embedded"
    )
    car_need = json.loads(json.dumps(need))
    car_need["inputs"][0]["subject_ref"] = "line_car"
    assert (
        embed(derivation, car_need, current_snapshot, assumptions, judgments)[0]
        == "interface_mismatch"
    )
    new_claim = json.loads(json.dumps(need))
    new_claim["required_claims"] = ["claim.line_car.tracking"]
    assert (
        embed(derivation, new_claim, current_snapshot, assumptions, judgments)[0]
        == "guarantee_shortfall"
    )

    # Snapshot A has the calibration, but no module that can produce the offset.
    status, outputs = reachable(baseline, complete_materials, second["goal"], 100)
    assert status == "blocked" and "lateral_offset" not in outputs
    assert all(module["output"] != "lateral_offset" for module in baseline)

    # Snapshot B adds only the offset estimator. Its calibration must be supplied.
    status, outputs = reachable(extended, car_materials, second["goal"], 100)
    assert status == "blocked"
    assert set(seed["addition"]["inputs"]) - outputs.keys() == {
        seed["missing_reviewed_material"]
    }

    # The same library and materials as the succeeding query, with less search budget.
    status, _ = reachable(extended, complete_materials, second["goal"], 1)
    assert status == "unknown"
    status, outputs = reachable(extended, complete_materials, second["goal"], 100)
    assert status == "planned"
    assert first_outputs[first["goal"]] & outputs[second["goal"]] == set(
        seed["rechecked_steps"]
    )
    assert seed["addition"]["id"] in outputs[second["goal"]]
    for step in seed["rechecked_steps"]:
        assert binding("pendulum", step, baseline) != binding("vehicle", step, extended)

    # Use measured observations from the two independently executed software models.
    measurements = json.loads((HERE / "../software/controls.result.json").read_text())
    tracked = measurements["line_follower"]
    assert tracked["nominal"]["late_peak_m"] <= tolerance
    assert tracked["reversed_observation"]["late_peak_m"] > tolerance
    assert measurements["cart_pole"]["nominal"]["accepted"]
    assert not measurements["cart_pole"]["reversed_observation"]["accepted"]
    print(
        "PASS: 3 shared calls, cart-pole derivation embedding within its boundary, cross-project subject mismatch, separate capability/material/budget gaps, rebound plan, and reversed-feedback rejection"
    )


if __name__ == "__main__":
    main()
