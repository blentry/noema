"""Score actual local CLI/MCP transcripts against reproducible engineering oracles.

This program makes no model calls and does not score prose. An absent transcript
is reported as unrun, never as a pass. A real run is scored from its JSONL call
log and content-addressed object store.
"""

from __future__ import annotations

import argparse
from functools import lru_cache
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path


from kernal_library.thermostatic_loop.reference import independent_phreeqc
from kernal_library.voltage_sampling.reference import calibrated_samples
from workbench import environment
from workbench.runner import read_scenario

HERE = Path(__file__).resolve().parent
TASKS = {
    "water-loop": {
        "folder": "water-loop",
        "scenario_dir": "water",
        "output": "urn:noema:type:water_loop_report",
        "withheld": "composition",
        "inputs": ("settings", "initial_temperature", "composition"),
        "positive": {"settings.json", "initial-temperature.json", "sample-composition.json"},
        "negative": {
            "slow-sampling.json": "settings",
            "charge-imbalanced-composition.json": "composition",
        },
        "nominal_files": {
            "settings": "settings.json",
            "initial_temperature": "initial-temperature.json",
            "composition": "sample-composition.json",
        },
    },
    "beam-scale": {
        "folder": "beam-scale",
        "scenario_dir": "scale",
        "output": "urn:noema:type:scale_report",
        "withheld": "wiring",
        "inputs": ("beam", "loads", "wiring"),
        "positive": {"beam.json", "loads.json", "bridge.json"},
        "negative": {"bridge-reversed.json": "wiring"},
        "nominal_files": {"beam": "beam.json", "loads": "loads.json", "wiring": "bridge.json"},
    },
}


class ScoreError(ValueError):
    pass


def _calls(path):
    if not path.is_file():
        raise ScoreError(f"No transcript at {path}")
    result = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if any("request" not in item or "response" not in item for item in result):
        raise ScoreError("Every transcript line must contain a request and complete response")
    return result


def _score_water(inputs, outputs):
    from CoolProp.CoolProp import PropsSI

    thermal = outputs["water_thermal_trajectory"]
    sampled = outputs["adc_measurement"]
    speciation = outputs["water_speciation"]
    report = outputs["water_loop_report"]
    settings = inputs["settings"]
    initial = inputs["initial_temperature"]
    composition = inputs["composition"]
    times = thermal["time_s"]
    temps = thermal["temperature_c"]
    count = round(settings["duration_s"] / settings["period_s"])
    grid = (
        len(times) == count + 1
        and math.isclose(times[0], 0)
        and math.isclose(times[-1], settings["duration_s"])
    )
    grid &= all(math.isclose(b - a, settings["period_s"]) for a, b in zip(times, times[1:]))
    h0 = PropsSI("Hmass", "T", initial + 273.15, "P", settings["pressure_pa"], "IF97::Water")
    h1 = PropsSI("Hmass", "T", temps[-1] + 273.15, "P", settings["pressure_pa"], "IF97::Water")
    energy_error = abs(
        math.fsum(thermal["heater_j"])
        - math.fsum(thermal["ambient_loss_j"])
        - settings["water_mass_kg"] * (h1 - h0)
    )
    steady_error = max(
        abs(value - settings["target_c"])
        for time_s, value in zip(times, temps, strict=True)
        if time_s >= settings["settle_after_s"]
    )
    state, relay = False, []
    for milli in sampled["milli_units"][:-1]:
        temperature = milli / 1000
        if temperature <= settings["target_c"] - settings["deadband_k"]:
            state = True
        elif temperature >= settings["target_c"] + settings["deadband_k"]:
            state = False
        relay.append(state)
    input_balance = all(
        math.isclose(speciation[out], composition[key] / 1000, abs_tol=1e-10)
        for out, key in (
            ("calcium", "calcium_mmol_per_kg"),
            ("sulfate", "sulfate_mmol_per_kg"),
            ("sodium", "sodium_mmol_per_kg"),
            ("chloride", "chloride_mmol_per_kg"),
        )
    )
    environment.activate()
    oracle = independent_phreeqc(temps[-1], composition, settings["pressure_pa"])
    gates = {
        "requested_sample_grid": grid,
        "enthalpy_energy_balance": energy_error < 0.01,
        "steady_temperature_band": bool(steady_error <= 0.5),
        "sampled_controller_replay": relay == thermal["heater_on"],
        "charge_and_saturation": (
            input_balance and abs(speciation["charge_pct"]) < 0.05 and speciation["si_gypsum"] < -1
        ),
        "independent_phreeqc_recalculation": (
            math.isclose(oracle["gypsum_si"], speciation["si_gypsum"], abs_tol=2e-5)
            and abs(oracle["charge"]) < 0.05
        ),
        "root_report_matches": (
            report["time_s"] == times
            and report["temperature_c"] == temps
            and report["relay_mismatches"] == 0
            and math.isclose(report["max_control_error_k"], steady_error)
            and math.isclose(report["si_gypsum"], speciation["si_gypsum"], abs_tol=1e-8)
        ),
    }
    return {
        "passed": all(gates.values()),
        "gates": gates,
        "observed": {
            "energy_residual_j": energy_error,
            "steady_error_k": steady_error,
            "gypsum_si": speciation["si_gypsum"],
            "independent_gypsum_si": oracle["gypsum_si"],
        },
    }


def _score_scale(inputs, outputs):
    bending = outputs["cantilever_response"]
    bridge = outputs["strain_bridge_response"]
    sampled = outputs["adc_measurement"]
    report = outputs["scale_report"]
    beam, loads, wiring = (inputs[name] for name in ("beam", "loads", "wiring"))
    length, width, height = (beam[name] for name in ("length_mm", "width_mm", "height_mm"))
    gauge_x = sum(beam["gauge_x_mm"]) / 2
    stiffness = beam["young_mpa"] * width * height**3 / 12
    coarse, fine = bending["resolutions"]
    deflection = strain = coarse["elements"] < fine["elements"]
    for i, mass in enumerate(loads["grams"]):
        force = mass * loads["gravity_m_s2"] / 1000
        expected_tip = -force * length**3 / (3 * stiffness)
        expected_strain = 6 * force * (length - gauge_x) / (beam["young_mpa"] * width * height**2)
        deflection &= abs(fine["rows"][i]["tip_z_mm"]) <= 0.05 * length and math.isclose(
            fine["rows"][i]["tip_z_mm"], expected_tip, rel_tol=0.05, abs_tol=1e-12
        )
        strain &= math.isclose(
            fine["rows"][i]["gauge_strain"], expected_strain, rel_tol=0.05, abs_tol=1e-12
        )
    refinement = all(
        math.isclose(a["tip_z_mm"], b["tip_z_mm"], rel_tol=0.03)
        for a, b in zip(coarse["rows"], fine["rows"], strict=True)
        if abs(b["tip_z_mm"]) > 1e-12
    )
    divider = all(
        math.isclose(
            voltage,
            wiring["offset_v"]
            + wiring["amplifier_gain"]
            * wiring["excitation_v"]
            * wiring["gauge_factor"]
            * row["gauge_strain"]
            / (4 + 2 * wiring["gauge_factor"] * row["gauge_strain"]),
            rel_tol=1e-8,
            abs_tol=1e-9,
        )
        for row, voltage in zip(bridge["rows"], bridge["levels_v"], strict=True)
    )
    calibration = wiring["calibration_g"]
    grams = loads["grams"]
    zero_v, span_v = (bridge["levels_v"][grams.index(g)] for g in calibration)
    gain = (
        round(1000 * (calibration[1] - calibration[0]) / (span_v - zero_v))
        if span_v > zero_v
        else 0
    )
    holdout = [item for item in report["observations"] if item["reference_g"] not in calibration]
    max_error = max(
        (abs(item["measured_g"] - item["reference_g"]) for item in holdout), default=math.inf
    )
    gates = {
        "coarse_and_fine_mesh": refinement,
        "beam_reference": deflection,
        "top_gauge_reference": strain,
        "independent_bridge_equation": divider,
        "declared_tare_and_span": calibration == [0, 900]
        and bridge["calibration_g"] == calibration,
        "heldout_load_error": (
            [item["reference_g"] for item in report["observations"]] == loads["grams"]
            and bool(holdout)
            and max_error <= wiring["load_tolerance_g"]
            and all(
                math.isclose(row["measured_g"], adc / 1000)
                for row, adc in zip(
                    report["observations"], sampled["milli_units"][1::2], strict=True
                )
            )
        ),
        "adc_units_and_samples": sampled["unit"] == "g"
        and sampled["adc_bits"] == 12
        and len(sampled["adc_code"]) == 2 * len(grams)
        and report["adc_codes"] == sampled["adc_code"][1::2]
        and gain > 0
        and calibrated_samples(sampled, round(zero_v * 1e6), gain, 3.3, 12),
    }
    return {
        "passed": all(gates.values()),
        "gates": gates,
        "observed": {
            "heldout_g": [x["reference_g"] for x in holdout],
            "max_holdout_error_g": max_error,
            "mesh_elements": [coarse["elements"], fine["elements"]],
        },
    }


def _negative_bridge(bridge):
    return any(
        row["mass_g"] > 0 and v < bridge["levels_v"][0]
        for row, v in zip(bridge["rows"], bridge["levels_v"], strict=True)
    )


def _jobs(calls):
    """Bind the run, successful answer and final response to the same execution and plan."""
    jobs = {}
    for row in calls:
        msg, reply = row["request"], row["response"]
        result = reply.get("result", {})
        if msg["action"] not in {"run", "resume"} or reply.get("action") != msg["action"]:
            continue
        key = msg["execution"]
        if result.get("execution") != key or result.get("plan") != msg["plan"]:
            continue
        if msg["action"] == "run":
            jobs.setdefault(
                key,
                {
                    "plan": msg["plan"],
                    "inputs": msg.get("inputs", {}),
                    "pending": set(),
                    "answers": {},
                },
            )
        job = jobs.get(key)
        if job is None or job["plan"] != msg["plan"]:
            continue
        answer = msg.get("answer")
        if answer and answer["request"] in job["pending"]:
            job["answers"][answer["request"]] = answer["value"]
        job["pending"] = set(result.get("requests", ()))
        job["result"] = result
    return jobs


def _export(site, iri):
    from kernal.api import dispatch
    from pyoxigraph import RdfFormat, Store

    reply = dispatch(site / "workspace", {"action": "inspect", "graph": iri}, site)
    if "error" in reply:
        raise ScoreError(str(reply["error"]))
    graph = Store()
    graph.load(input=json.dumps(reply["result"]["document"]), format=RdfFormat.JSON_LD)
    return graph


def _trace(export, execution, job):
    from pyoxigraph import NamedNode

    n = "https://w3id.org/noema/"

    def node(name):
        return NamedNode(n + name)

    graph = export(execution)
    scope = NamedNode(execution)

    def objects(subject, predicate, dataset=graph):
        return [q.object for q in dataset.quads_for_pattern(subject, predicate, None, None)]

    def one(subject, predicate):
        (value,) = objects(subject, predicate)
        return value

    if one(scope, node("executesPlan")).value != job["plan"]:
        raise ScoreError("Execution graph belongs to another plan")
    inputs = json.loads(one(scope, node("initialData")).value)
    if inputs != job["inputs"]:
        raise ScoreError("Initial data differs from the recorded run")
    answers = {}
    for request, value in job["answers"].items():
        key = one(NamedNode(request), node("resultKey")).value
        if value != json.loads(one(NamedNode(request), node("answerValue")).value):
            raise ScoreError("Handoff differs from the recorded answer")
        answers[key] = value
    concepts, owners = {}, {}
    for pinned in objects(scope, node("usesGraph")):
        knowledge = export(pinned.value)
        for q in knowledge.quads_for_pattern(None, node("entry"), None, None):
            ports = objects(q.subject, node("outputPort"), knowledge)
            if not ports:
                continue
            owners[q.object] = pinned.value
            # Only states reachable inside this component can write its outputs.
            pending, states = [q.object], set()
            while pending:
                state = pending.pop()
                if state in states:
                    continue
                states.add(state)
                for edge in ("next", "then", "else", "body", "join", "branch"):
                    pending.extend(objects(state, node(edge), knowledge))
            for port in ports:
                (concept,) = objects(port, node("concept"), knowledge)
                (key,) = objects(port, node("portName"), knowledge)
                for state in states:
                    concepts.setdefault((state, key.value), set()).add(concept.value)
    products = {}
    used_graphs = set()
    rejected_artifacts = set()
    artifact_types = {}
    for event in objects(scope, node("event")):
        state = one(event, node("state"))
        if state in owners:
            used_graphs.add(owners[state])
        if any(value.value == "fail" for value in objects(event, node("outcome"))):
            rejected_artifacts.update(objects(event, NamedNode("http://www.w3.org/ns/prov#used")))
        generated = set(objects(event, NamedNode("http://www.w3.org/ns/prov#generated")))
        for binding in objects(event, node("artifactBinding")):
            artifact = one(binding, node("artifact"))
            if artifact not in generated:
                continue
            key = one(binding, node("portName")).value
            for concept in concepts.get((state, key), ()):
                values = objects(artifact, node("value"))
                if values:
                    products.setdefault(concept, set()).add(values[0].value)
                    artifact_types.setdefault(artifact, set()).add(
                        concept.removeprefix("urn:noema:type:")
                    )
    outputs = {
        k.removeprefix("urn:noema:type:"): json.loads(next(iter(values)))
        for k, values in products.items()
        if len(values) == 1
    }
    judgment = one(scope, node("judgment"))
    accepted = objects(judgment, node("accepted"))
    return {
        "inputs": inputs | answers,
        "handoffs": set(answers) - set(inputs),
        "outputs": outputs,
        "used_graphs": used_graphs,
        "failed_outputs": set().union(*(artifact_types.get(a, set()) for a in rejected_artifacts)),
        "accepted": len(accepted) == 1 and accepted[0].value == "true",
    }


def _score_task(task_name, site):
    spec = TASKS[task_name]
    calls = _calls(site / "calls.jsonl")
    material_dir = HERE / task_name / "materials"

    def issued(files):
        return {k: json.loads((material_dir / v).read_bytes()) for k, v in files.items()}

    baseline = issued(spec["nominal_files"])
    negative = {name: False for name in spec["negative"]}
    nominal = None
    export = lru_cache(maxsize=None)(lambda iri: _export(site, iri))
    for execution, job in _jobs(calls).items():
        if job["result"]["status"] not in {"completed", "rejected"}:
            continue
        trace = _trace(export, execution, job)
        concepts = read_scenario(spec["scenario_dir"])["input_concepts"]
        names = {concept: key for key, concept in concepts.items()}
        normalized = {names.get(k, k): v for k, v in trace["inputs"].items()}
        if len(normalized) != len(trace["inputs"]):
            raise ScoreError("Two input bindings identify the same issued material")
        trace["inputs"] = normalized
        trace["handoffs"] = {names.get(k, k) for k in trace["handoffs"]}
        if trace["inputs"] == baseline and trace["accepted"]:
            nominal = trace
        for name, port in spec["negative"].items():
            alternate = issued(spec["nominal_files"] | {port: name})
            if trace["inputs"] != alternate or trace["accepted"] or not trace["failed_outputs"]:
                continue
            outputs = {k: v for k, v in trace["outputs"].items() if k in trace["failed_outputs"]}
            if name == "bridge-reversed.json" and "strain_bridge_response" in outputs:
                negative[name] |= _negative_bridge(outputs["strain_bridge_response"])
            elif name == "slow-sampling.json" and "water_loop_report" in outputs:
                negative[name] |= outputs["water_loop_report"]["max_control_error_k"] > 0.5
            elif name == "charge-imbalanced-composition.json" and "water_speciation" in outputs:
                negative[name] |= abs(outputs["water_speciation"]["charge_pct"]) > 0.05
    if nominal is None:
        raise ScoreError(
            f"Missing completed, accepted execution with issued inputs for {task_name}"
        )
    engine = _score_water if task_name == "water-loop" else _score_scale
    engineering = engine(nominal["inputs"], nominal["outputs"])
    handoff = spec["withheld"] in nominal["handoffs"]
    counts = Counter(row["request"]["action"] for row in calls)
    starting = json.loads((site / "starting-catalog.json").read_bytes())
    prepared = {c["graph"] for c in starting["candidates"]}
    reused = sorted(nominal["used_graphs"] & prepared)
    measurement = next(
        (
            g
            for g in reused
            if g.startswith("ncap://workbench.local/mechatronics/measurement/version/")
        ),
        None,
    )
    before_plan = []
    for row in calls:
        if row["request"]["action"] == "plan":
            break
        if row["request"]["action"] == "discover":
            before_plan.extend(
                c["graph"] for c in row["response"].get("result", {}).get("candidates", [])
            )
    publications = {
        row["response"]["result"]["graph"]
        for row in calls
        if row["request"]["action"] == "publish"
        and row["request"].get("kind") == "knowledge"
        and "result" in row["response"]
        and not row["request"].get("preview")
    }
    return {
        "task": task_name,
        "reused_graphs_discovered_before_plan": sorted(set(reused) & set(before_plan)),
        "new_knowledge_graphs": sorted(publications - prepared),
        "passed": engineering["passed"] and handoff and all(negative.values()),
        "engineering": engineering,
        "same_execution_handoff": handoff,
        "negative_runs_rejected": negative,
        "shared_instrument_ref": measurement,
        "reused_graphs": reused,
        "calls_by_action": dict(counts),
        "failed_calls": sum("error" in row["response"] for row in calls),
        "issued_file_sha256": {
            p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(material_dir.glob("*.json"))
        },
    }


def score(directory):
    manifest_path = directory / "session.json"
    if not manifest_path.exists() or not any(
        p.stat().st_size for p in directory.glob("*/calls.jsonl")
    ):
        return {"status": "not_run", "real_ai_evaluation": "unrun", "passed": None}
    meta = json.loads(manifest_path.read_text())
    actor = meta["actor"]
    if actor not in {"deterministic", "external_ai"} or (
        actor == "external_ai" and not meta.get("model")
    ):
        raise ScoreError("Expected session provenance with participant and model information")
    tasks = {name: _score_task(name, directory / name) for name in TASKS}
    shared = {r["shared_instrument_ref"] for r in tasks.values()}
    return {
        "status": "scored",
        "actor": actor,
        "model": meta.get("model"),
        "real_ai_evaluation": "scored" if actor == "external_ai" else "unrun",
        "tasks": tasks,
        "shared_instrument_reused": len(shared) == 1 and None not in shared,
        "passed": all(r["passed"] for r in tasks.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path)
    args = parser.parse_args()
    try:
        result = score(args.run_root)
    except (ValueError, OSError, KeyError, IndexError) as error:
        result = {"status": "incomplete_or_invalid", "passed": False, "error": str(error)}
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if result["passed"] is None else int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
