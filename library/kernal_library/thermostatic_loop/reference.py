"""Independent checks against measurements, reference values and numerical bounds."""

import math


def _step_balance(model, cfg, cp):
    ts = model["temperature_c"]
    if len(ts) != len(model["time_s"]):
        return False
    dt = cfg["period_s"]
    for t0, t1, state, heat, loss in zip(ts[:-1], ts[1:], model["heater_on"],
                                        model["heater_j"], model["ambient_loss_j"], strict=True):
        if heat != (cfg["heater_w"] * dt if state else 0):
            return False
        if not math.isclose(loss, cfg["loss_w_per_k"] * (t0 - cfg["ambient_c"]) * dt, abs_tol=1e-8):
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
        expected_si = (
            ions["log_activity_ca"]
            + ions["log_activity_so4"]
            + 2 * ions["log_activity_water"]
            - ions["log_k"]
        )
        return (
            abs(expected_si - ions["si_gypsum"]) < 1e-7
            and abs(ions["charge_pct"]) < 0.05
            and all(
                abs(ions[element] * 1000 - sample[element + "_mmol_per_kg"]) < 1e-6
                for element in ("calcium", "sulfate", "sodium", "chloride")
            )
        )
    if stage in {"assess", "water"}:
        report = outputs["water_report"]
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
