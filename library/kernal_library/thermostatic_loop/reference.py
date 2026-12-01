"""Independent checks against measurements, reference values and numerical bounds."""

import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def independent_phreeqc(temp_c, composition, pressure_pa):
    """Calculate one sample state independently from the submitted composition."""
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
            raise ValueError("Independent PHREEQC calculation failed: " + run.stderr[-500:])
        rows = [
            line.split() for line in (cwd / "score.sel").read_text().splitlines() if line.strip()
        ]
        if len(rows) != 2:
            raise ValueError("Independent PHREEQC calculation returned no unique state")
        return dict(zip(rows[0], map(float, rows[1]), strict=True))


def _step_balance(model, cfg, cp):
    ts = model["temperature_c"]
    if len(ts) != len(model["time_s"]):
        return False
    dt = cfg["period_s"]
    for t0, t1, state, heat, loss in zip(ts[:-1], ts[1:], model["heater_on"],
                                        model["heater_j"], model["ambient_loss_j"], strict=True):
        if heat != (cfg["heater_w"] * dt if state else 0):
            return False
        conductance = cfg["loss_w_per_k"]
        capacity = cfg["water_mass_kg"] * cp
        net_power = heat / dt - conductance * (t0 - cfg["ambient_c"])
        # Analytic response for constant cp at room temperature. The 2% bound
        # also covers the local variation of liquid-water cp in this reference case.
        change = (net_power * -math.expm1(-conductance * dt / capacity) / conductance
                  if conductance else net_power * dt / capacity)
        if not math.isclose(t1 - t0, change, rel_tol=0.02, abs_tol=2e-6):
            return False
        if not math.isclose(cfg["water_mass_kg"] * cp * (t1 - t0), heat - loss, rel_tol=0.02, abs_tol=0.005):
            return False
    return True


def check(outputs, parameters):
    ref, inputs = parameters["reference"], parameters["inputs"]
    stage = ref["stage"]
    if stage == "thermal":
        model, signal = outputs["thermal"], outputs["signal"]
        cfg = inputs["settings"]
        times = [i * cfg["period_s"] for i in range(1 + round(cfg["duration_s"] / cfg["period_s"]))]
        temperatures = model["temperature_c"]
        if (
            times != model["time_s"]
            or times != signal["time_s"]
            or temperatures[0] != inputs["initial_temperature"]
        ):
            return False
        # Liquid-water cp approximation at room temperature, checked against the discrete energy budget.
        work = sum(model["heater_j"]) - sum(model["ambient_loss_j"])
        heat = cfg["water_mass_kg"] * ref["cp_j_kg_k"] * (temperatures[-1] - temperatures[0])
        return _step_balance(model, cfg, ref["cp_j_kg_k"]) and math.isclose(work, heat, rel_tol=0.02) and all(
            math.isclose(t * cfg["volts_per_deg_c"], v)
            for t, v in zip(temperatures, signal["voltage_v"], strict=True)
        )
    if stage == "chemistry":
        ions = outputs["ions"]
        sample = inputs["composition"]
        trajectory = inputs["thermal"]
        oracle = independent_phreeqc(
            trajectory["temperature_c"][-1], sample, trajectory["settings"]["pressure_pa"]
        )
        expected_si = (
            ions["log_activity_ca"]
            + ions["log_activity_so4"]
            + 2 * ions["log_activity_water"]
            - ions["log_k"]
        )
        return (
            math.isclose(ions["si_gypsum"], oracle["gypsum_si"], rel_tol=0, abs_tol=2e-5)
            and math.isclose(ions["temp_c"], oracle["temp"], rel_tol=0, abs_tol=1e-7)
            and math.isclose(ions["charge_pct"], oracle["charge"], rel_tol=0, abs_tol=1e-6)
            and abs(expected_si - ions["si_gypsum"]) < 1e-7
            and abs(ions["charge_pct"]) < 0.05
            and all(
                abs(ions[element] * 1000 - sample[element + "_mmol_per_kg"]) < 1e-6
                for element in ("calcium", "sulfate", "sodium", "chloride")
            )
        )
    if stage in {"assess", "water"}:
        report = outputs["water_report"]
        if stage == "water":
            reference = independent_phreeqc(
                report["temperature_c"][-1], inputs["composition"], inputs["settings"]["pressure_pa"]
            )
            if not math.isclose(report["si_gypsum"], reference["gypsum_si"], rel_tol=0, abs_tol=2e-5):
                return False
        elif report["si_gypsum"] != inputs["ions"]["si_gypsum"]:
            return False
        values = [
            v
            for t, v in zip(report["time_s"], report["temperature_c"], strict=True)
            if t >= ref["settle_s"]
        ]
        return (
            bool(values)
            and max(abs(t - ref["target_c"]) for t in values) <= ref["max_temp_error"]
            and abs(report["charge_error_pct"]) <= 0.05
        )
    raise ValueError(f"Unknown reference check: {stage}")
