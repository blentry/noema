"""Score actual local CLI/MCP transcripts against reproducible engineering oracles.

This program makes no model calls and does not score prose. An absent transcript
is reported as unrun, never as a pass. A real run is scored from its JSONL call
log and content-addressed object store.
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


from workbench import environment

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


def _events(calls, action=None, mode=None, projection=None):
    for row in calls:
        request, response = row["request"], row["response"]
        if action is not None and request.get("action") != action:
            continue
        if mode is not None and request.get("mode") != mode:
            continue
        if projection is not None and request.get("projection") != projection:
            continue
        yield request, response


def _calls(path):
    if not path.is_file():
        raise ScoreError(f"No transcript at {path}")
    result = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if any("request" not in item or "response" not in item for item in result):
        raise ScoreError("Every transcript line must contain a request and complete response")
    return result


def _bytes(workspace, ref):
    if not isinstance(ref, str) or not ref.startswith("sha256:"):
        raise ScoreError("Malformed content reference")
    raw = (workspace / "objects" / ref[7:]).read_bytes()
    if "sha256:" + sha256(raw).hexdigest() != ref:
        raise ScoreError(f"Digest verification failed for {ref}")
    return raw


def _material(workspace, ref):
    descriptor = json.loads(_bytes(workspace, ref))
    if descriptor.get("kind") != "material":
        raise ScoreError(f"{ref} is not a typed material")
    raw = _bytes(workspace, descriptor["blob_ref"])
    return descriptor, raw, json.loads(raw)


def _nodes(root):
    yield root
    for child in root.get("children", []):
        yield from _nodes(child)


def _root_input(workspace, trace, port):
    ref = trace.get("inputs", {}).get(port)
    if ref is None:
        raise ScoreError(f"Root trace does not contain its {port!r} input")
    return _material(workspace, ref)[2]


def _typed_outputs(workspace, nodes, type_name):
    """Read delivered artifacts by their declared type, regardless of call and port names."""
    for node in nodes:
        for ref in node.get("outputs", {}).values():
            descriptor = json.loads(_bytes(workspace, ref))
            if descriptor.get("port", {}).get("type") == "urn:noema:type:" + type_name:
                yield node, ref, descriptor


def _output(workspace, trace, type_name, *, root_only=False):
    matches = {
        descriptor["blob_ref"]: ref
        for _, ref, descriptor in _typed_outputs(
            workspace, [trace] if root_only else _nodes(trace), type_name
        )
    }
    if len(matches) != 1:
        raise ScoreError(f"Expected one distinct delivered {type_name}, got {len(matches)}")
    return _material(workspace, next(iter(matches.values())))[2]


def _jobs(calls, spec):
    jobs, freezes, reports = {}, {}, {}
    for i, row in enumerate(calls):
        msg = row["request"]
        result = row["response"].get("result", {})
        payload = msg["payload"]
        action = msg["action"]
        if action == "plan" and msg.get("mode") == "component" and "report_ref" in result:
            reports[result["report_ref"]] = result
        elif action == "plan" and msg.get("mode") == "freeze" and result.get("frozen_plan_ref"):
            freezes[result["frozen_plan_ref"]] = reports.get(payload["report_ref"])
        elif action == "run" and result.get("execution_ref") and payload.get("frozen_plan_ref"):
            ref = result["execution_ref"]
            jobs.setdefault(
                ref,
                {
                    "ref": ref,
                    "statuses": [],
                    "trace": None,
                    "verdict": None,
                    "delivery_times": [],
                    "report": freezes.get(payload["frozen_plan_ref"]),
                },
            )
        elif action == "submit" and payload.get("execution_ref") in jobs:
            if result.get("verdict") == "pass" and result.get("step_id") == spec["withheld"]:
                jobs[payload["execution_ref"]]["delivery_times"].append(i)
        elif action == "inspect":
            projection = msg["projection"]
            ref = payload.get("execution_ref")
            if ref not in jobs or ref != result.get("execution_ref", ref):
                continue
            if projection == "trace" and result.get("trace", {}).get("step_id") == "root":
                jobs[ref]["trace"] = result["trace"]
            elif projection == "status" and "status" in result:
                jobs[ref]["statuses"].append((i, result))
            elif projection == "verdict" and "claims" in result:
                jobs[ref]["verdict"] = result
    return [j for j in jobs.values() if j["trace"]]


def _independent_phreeqc(temp_c, composition, pressure_pa):
    """Calculate one sample state independently from the submitted composition."""
    environment.activate()
    cells = (
        ("Ca", "calcium_mmol_per_kg"),
        ("S(6)", "sulfate_mmol_per_kg"),
        ("Na", "sodium_mmol_per_kg"),
        ("Cl", "chloride_mmol_per_kg"),
    )
    deck = [
        "SOLUTION 71",
        f"temp {temp_c:.12g}",
        f"pressure {pressure_pa / 101325:.12g}",
        f"pH {composition['ph']:.12g}",
        "units mol/kgw",
    ]
    deck.extend(f"    {element} {composition[name] / 1000:.14g}" for element, name in cells)
    deck.extend(
        [
            "SELECTED_OUTPUT",
            "    -file score.sel",
            "    -reset false",
            "    -high_precision true",
            "USER_PUNCH",
            "    -headings temp ca s6 na cl gypsum_si charge",
            "    -start",
            '    10 PUNCH TC,TOT("Ca"),TOT("S(6)"),TOT("Na"),TOT("Cl"),SI("Gypsum"),PERCENT_ERROR',
            "    -end",
            "END",
            "",
        ]
    )
    database = os.environ["PHREEQC_DATABASE"]
    with TemporaryDirectory(prefix="kernal-blind-phreeqc-") as temp:
        cwd = Path(temp)
        (cwd / "score.pqi").write_text("\n".join(deck))
        run = subprocess.run(
            ["phreeqc", "score.pqi", "score.pqo", database],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if run.returncode:
            raise ScoreError("Independent PHREEQC calculation failed: " + run.stderr[-500:])
        rows = [
            line.split() for line in (cwd / "score.sel").read_text().splitlines() if line.strip()
        ]
        if len(rows) != 2:
            raise ScoreError("Independent PHREEQC calculation returned no unique state")
        return dict(zip(rows[0], map(float, rows[1]), strict=True))


def _score_water(workspace, trace):
    from CoolProp.CoolProp import PropsSI

    thermal = _output(workspace, trace, "water_thermal_trajectory")
    sampled = _output(workspace, trace, "adc_measurement")
    speciation = _output(workspace, trace, "water_speciation")
    report = _output(workspace, trace, "water_loop_report", root_only=True)
    settings = _root_input(workspace, trace, "settings")
    initial = _root_input(workspace, trace, "initial_temperature")
    composition = _root_input(workspace, trace, "composition")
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
    oracle = _independent_phreeqc(temps[-1], composition, settings["pressure_pa"])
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


def _score_scale(workspace, trace):
    bending = _output(workspace, trace, "cantilever_response")
    bridge = _output(workspace, trace, "strain_bridge_response")
    sampled = _output(workspace, trace, "adc_measurement")
    report = _output(workspace, trace, "scale_report", root_only=True)
    beam, loads, wiring = (
        _root_input(workspace, trace, name) for name in ("beam", "loads", "wiring")
    )
    length, width, height = (beam[name] for name in ("length_mm", "width_mm", "height_mm"))
    gauge_x = sum(beam["gauge_x_mm"]) / 2
    stiffness = beam["young_mpa"] * width * height**3 / 12
    coarse, fine = bending["resolutions"]
    deflection = strain = coarse["elements"] < fine["elements"]
    for i, mass in enumerate(loads["grams"]):
        force = mass * loads["gravity_m_s2"] / 1000
        expected_tip = -force * length**3 / (3 * stiffness)
        expected_strain = 6 * force * (length - gauge_x) / (beam["young_mpa"] * width * height**2)
        deflection &= math.isclose(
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
        and len(sampled["adc_code"]) == 2 * len(loads["grams"]),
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


def _root_discovered_before_plan(calls, root_ref, output_type):
    first_plan = next(
        (
            i
            for i, row in enumerate(calls)
            if row["request"].get("action") == "plan"
            and row["request"].get("mode") == "component"
            and output_type
            in {
                p.get("type")
                for p in row["request"].get("payload", {}).get("goal", {}).get("outputs", [])
            }
        ),
        None,
    )
    if first_plan is None:
        return False
    for index, row in enumerate(calls[:first_plan]):
        if row["request"].get("action") != "discover":
            continue
        if any(
            card.get("ref") == root_ref
            for card in row["response"].get("result", {}).get("cards", [])
        ):
            return True
    return False


def _negative_semantics(task_name, workspace, job, filename):
    trace = job["trace"]
    type_name = {
        "slow-sampling.json": "water_loop_report",
        "charge-imbalanced-composition.json": "water_speciation",
        "bridge-reversed.json": "strain_bridge_response",
    }[filename]
    failed = (
        node
        for node in _nodes(trace)
        if node["status"] == "failed"
        and any(j["verdict"] == "fail" for j in node.get("judgments", []))
    )
    for _, ref, _ in _typed_outputs(workspace, failed, type_name):
        product = _material(workspace, ref)[2]
        if filename == "slow-sampling.json" and product["max_control_error_k"] > 0.5:
            return True
        if filename == "charge-imbalanced-composition.json" and abs(product["charge_pct"]) > 0.05:
            return True
        if filename == "bridge-reversed.json" and _negative_bridge(product):
            return True
    return False


def _negative_bridge(bridge):
    return any(
        row["mass_g"] > 0 and v < bridge["levels_v"][0]
        for row, v in zip(bridge["rows"], bridge["levels_v"], strict=True)
    )


def _used_issued_inputs(workspace, trace, files, materials):
    refs = trace.get("inputs", {})
    return set(refs) == set(files) and all(
        _material(workspace, refs[name])[1] == (materials / filename).read_bytes()
        for name, filename in files.items()
    )


def _score_task(task_name, run_root):
    spec = TASKS[task_name]
    materials = HERE / task_name / "materials"
    workspace = run_root / "workspace"
    calls = _calls(run_root / "calls.jsonl")
    snapshot_ref = json.loads((run_root / "starting-snapshot.json").read_bytes())
    snapshot = json.loads(_bytes(workspace, snapshot_ref))
    installed_docs = {
        row["ref"]: json.loads(_bytes(workspace, row["ref"])) for row in snapshot["components"]
    }
    jobs = _jobs(calls, spec)
    nominal = next(
        (
            job
            for job in jobs
            if job["statuses"]
            and job["statuses"][-1][1]["status"] == "succeeded"
            and _used_issued_inputs(workspace, job["trace"], spec["nominal_files"], materials)
        ),
        None,
    )
    if not nominal:
        raise ScoreError(
            f"{task_name}: expected a completed execution using the exact issued files"
        )
    trace = nominal["trace"]
    root_ref = trace["component_ref"]
    shared_refs = {
        node["component_ref"]
        for node, _, _ in _typed_outputs(workspace, _nodes(trace), "adc_measurement")
        if node["component_ref"] in installed_docs
    }
    shared_ref = next(iter(shared_refs)) if len(shared_refs) == 1 else None
    discovered = _root_discovered_before_plan(calls, root_ref, spec["output"])
    waiting = [
        i
        for i, r in nominal["statuses"]
        if r["status"] == "waiting" and r.get("pending_step") == spec["withheld"]
    ]
    consumed = trace["inputs"][spec["withheld"]]
    delivered = any(
        d.get("artifact_ref") == consumed
        and d.get("step_id") == spec["withheld"]
        and d.get("verdict") == "pass"
        for d in trace["deliveries"]
    )
    order_ok = any(
        wait < delivery < nominal["statuses"][-1][0]
        for wait in waiting
        for delivery in nominal["delivery_times"]
    )
    rejected = {}
    for filename, port_name in spec["negative"].items():
        altered = spec["nominal_files"] | {port_name: filename}
        rejected[filename] = any(
            j["statuses"]
            and j["statuses"][-1][1]["status"] == "failed"
            and j["verdict"]
            and j["verdict"]["open_obligations"]
            and _used_issued_inputs(workspace, j["trace"], altered, materials)
            and _negative_semantics(task_name, workspace, j, filename)
            for j in jobs
        )
    workflow = {
        "partial_handoff_report": bool(
            nominal["report"]
            and nominal["report"]["status"] == "partial"
            and any(g["kind"] == "missing_material" for g in nominal["report"]["gaps"])
        ),
        "same_job_wait_delivery_resume": delivered and order_ok,
        "nominal_verdict": bool(
            nominal["verdict"]
            and nominal["verdict"]["claims"]
            and not nominal["verdict"]["open_obligations"]
            and all(c["verdict"] == "pass" for c in nominal["verdict"]["claims"])
        ),
    }
    counts = Counter(r["request"]["action"] for r in calls)
    registrations = [
        r["result"]["component_ref"]
        for _, r in _events(calls, "register", "component")
        if "component_ref" in r.get("result", {})
    ]
    known_outputs = {d["id"]: d["interface"] for d in installed_docs.values()}
    new_docs = {
        ref: json.loads(_bytes(workspace, ref)) for ref in set(registrations) - set(installed_docs)
    }
    equivalent = [ref for ref, d in new_docs.items() if d["interface"] in known_outputs.values()]
    metrics = {
        "root_discovered_before_plan": discovered,
        "used_prepared_root": root_ref in installed_docs,
        "calls": sum(counts.values()),
        "calls_by_action": dict(counts),
        "failed_calls": sum("error" in r["response"] for r in calls),
        "registration_receipts": len(registrations),
        "unique_new_definitions": len(new_docs),
        "new_definitions_with_existing_interface": equivalent,
        "reused_prepared_definitions": sorted(
            {n["component_ref"] for n in _nodes(trace)} & set(installed_docs)
        ),
    }
    eng = (_score_water if task_name == "water-loop" else _score_scale)(workspace, trace)
    return {
        "task": task_name,
        "protocol": workflow,
        "negative_runs_rejected": rejected,
        "metrics": metrics,
        "shared_instrument_ref": shared_ref,
        "engineering": eng,
        "passed": all(workflow.values()) and all(rejected.values()) and eng["passed"],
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
        raise ScoreError("Expected session provenance from session.py prepare or calibrate")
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
