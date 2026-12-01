"""A well-mixed thermostatic water loop and equilibrium speciation of a dilute sample."""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from CoolProp.CoolProp import PropsSI


FLUID = "IF97::Water"


def _enthalpy(temp_c, pressure_pa):
    from CoolProp.CoolProp import PhaseSI

    if PhaseSI("T", temp_c + 273.15, "P", pressure_pa, FLUID) not in {"liquid", "supercritical_liquid"}:
        raise ValueError("The thermal model requires liquid water")
    return PropsSI("Hmass", "T", temp_c + 273.15, "P", pressure_pa, FLUID)


def _relay(measured_c, settings, previous):
    if measured_c <= settings["target_c"] - settings["deadband_k"]:
        return True
    if measured_c >= settings["target_c"] + settings["deadband_k"]:
        return False
    return previous


def _advance(temp_c, duration, power, settings):
    """Integrate the liquid heat balance with the relay fixed over one control interval."""
    from scipy.integrate import solve_ivp

    pressure = settings["pressure_pa"]
    mass = settings["water_mass_kg"]

    def rates(time, state):
        temperature = state[0]
        loss_w = settings["loss_w_per_k"] * (temperature - settings["ambient_c"])
        cp = PropsSI("Cpmass", "T", temperature + 273.15, "P", pressure, FLUID)
        return [(power - loss_w) / (mass * cp), loss_w]

    solution = solve_ivp(rates, (0, duration), [temp_c, 0.0], rtol=1e-9, atol=1e-10)
    if not solution.success:
        raise ValueError(f"Thermal integration failed: {solution.message}")
    final, loss_j = map(float, solution.y[:, -1])
    _enthalpy(final, pressure)
    return final, loss_j


def _plant(settings, initial_c):
    dt = settings["period_s"]
    duration = settings["duration_s"]
    mass = settings["water_mass_kg"]
    pressure = settings["pressure_pa"]
    slope = settings["volts_per_deg_c"]
    rc = settings["resistance_ohm"] * settings["capacitance_f"]
    if min(dt, duration, mass, pressure, slope, rc, settings["heater_w"]) <= 0:
        raise ValueError("Thermal, sensor and sampling parameters must be positive")
    steps = round(duration / dt)
    if not math.isclose(steps * dt, duration) or steps < 2:
        raise ValueError("Duration must contain an integral number of sample periods")
    if not 0 < initial_c < settings["target_c"] < 85 or settings["loss_w_per_k"] < 0:
        raise ValueError("Expected a liquid water heating run between 0 and 85 degC")
    if settings["deadband_k"] <= 0 or not 0 <= settings["settle_after_s"] < duration:
        raise ValueError("Invalid controller acceptance window")
    _enthalpy(initial_c, pressure)
    temps = [initial_c]
    samples = [initial_c * slope]
    filtered = samples[0]
    gain = round(1000 / slope)
    if not math.isclose(gain * slope, 1000):
        raise ValueError("Sensor gain must have an exact integer milli-degree per volt encoding")
    heat, loss, switches = [], [], []
    heating = False
    for _ in range(steps):
        # Predict the sampled front end so that feedback can be solved inside a single bound step.
        # The independent instrument Component later evaluates the same waveform in ngspice and C.
        code = math.floor(filtered * 4095 / 3.3 + 0.5)
        measured_c = code * 3.3 / 4095 / slope
        heating = _relay(measured_c, settings, heating)
        input_j = settings["heater_w"] * dt if heating else 0.0
        next_c, loss_j = _advance(temps[-1], dt, input_j / dt, settings)
        heat.append(input_j)
        loss.append(loss_j)
        switches.append(heating)
        voltage = next_c * slope
        if not 0 <= voltage <= 3.3:
            raise ValueError("Sensor outside ADC range")
        # Exact RC solution for linear interpolation of consecutive voltage knots.
        slew = (voltage - samples[-1]) / dt
        filtered = voltage - rc * slew + (filtered - samples[-1] + rc * slew) * math.exp(-dt / rc)
        samples.append(voltage)
        temps.append(next_c)
    times = [i * dt for i in range(steps + 1)]
    return {
        "signal": {
            "time_s": times,
            "voltage_v": samples,
            "unit": "Cel",
            "zero_uv": 0,
            "gain_milli_per_v": gain,
            "resistance_ohm": settings["resistance_ohm"],
            "capacitance_f": settings["capacitance_f"],
        },
        "thermal": {
            "settings": settings,
            "time_s": times,
            "temperature_c": temps,
            "heater_j": heat,
            "ambient_loss_j": loss,
            "heater_on": switches,
        },
    }


def thermal(inputs, parameters):
    return _plant(inputs["settings"], inputs["initial_temperature"])


def _phree_paths():
    exe = shutil.which("phreeqc")
    if not exe:
        raise FileNotFoundError("PHREEQC is missing from the tool PATH")
    database = os.environ.get("PHREEQC_DATABASE")
    if not database:
        raise FileNotFoundError("Set PHREEQC_DATABASE to the pinned phreeqc.dat")
    return Path(exe), Path(database).resolve(strict=True)


def _phree(text, selected_name):
    exe, db = _phree_paths()
    with tempfile.TemporaryDirectory(prefix="kernal-water-") as name:
        directory = Path(name)
        (directory / "case.pqi").write_text(text)
        command = [str(exe), "case.pqi", "case.pqo", str(db)]
        result = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=50)
        if result.returncode:
            raise RuntimeError(f"PHREEQC exited with {result.returncode}: {result.stderr[-1000:]}")
        lines = [
            line.split()
            for line in (directory / selected_name).read_text().splitlines()
            if line.strip()
        ]
    header, *data = lines
    return [dict(zip(header, row, strict=True)) for row in data], hashlib.sha256(
        db.read_bytes()
    ).hexdigest()


def chemistry(inputs, parameters):
    plant = inputs["thermal"]
    composition = inputs["composition"]
    temp = plant["temperature_c"][-1]
    solutes = {"Ca": "calcium", "S(6)": "sulfate", "Na": "sodium", "Cl": "chloride"}
    concentrations = {}
    for name in solutes.values():
        molality = float(composition[name + "_mmol_per_kg"])
        if not math.isfinite(molality) or molality <= 0 or molality > 20:
            raise ValueError(f"{name} must be in the declared dilute composition interval")
        concentrations[name] = molality / 1000
    pH = float(composition["ph"])
    if not 2 < pH < 12:
        raise ValueError("pH outside model range")
    pressure = plant["settings"]["pressure_pa"]
    solution = "\n".join(
        f"    {element} {concentrations[name]:.14g}" for element, name in solutes.items()
    )
    deck = f"""TITLE Dissolved ions in the final water sample
SOLUTION 1
    temp {temp:.12g}
    pressure {pressure / 101325:.12g}
    pH {pH:.12g}
    units mol/kgw
{solution}
SELECTED_OUTPUT
    -file ions.sel
    -reset false
    -high_precision true
USER_PUNCH
    -headings temp_c calcium sulfate sodium chloride si_gypsum log_activity_ca log_activity_so4 log_activity_water log_k charge_pct
    -start
    10 PUNCH TC, TOT("Ca"), TOT("S(6)"), TOT("Na"), TOT("Cl")
    20 PUNCH SI("Gypsum"), LA("Ca+2"), LA("SO4-2"), LA("H2O"), LK_PHASE("Gypsum"), PERCENT_ERROR
    -end
END
"""
    rows, db_hash = _phree(deck, "ions.sel")
    if len(rows) != 1:
        raise ValueError("Expected a single equilibrium speciation")
    row = {key: float(value) for key, value in rows[0].items()}
    return {
        "ions": {
            **row,
            "input_mol_per_kg": concentrations,
            "database_sha256": db_hash,
            "requested_temp_c": temp,
            "pressure_pa": pressure,
        }
    }


def _energy_residual(plant):
    t = plant["temperature_c"]
    cfg = plant["settings"]
    stored = cfg["water_mass_kg"] * (
        _enthalpy(t[-1], cfg["pressure_pa"]) - _enthalpy(t[0], cfg["pressure_pa"])
    )
    return math.fsum(plant["heater_j"]) - math.fsum(plant["ambient_loss_j"]) - stored


def _thermal_steps_valid(plant):
    cfg = plant["settings"]
    dt = cfg["period_s"]
    ts = plant["temperature_c"]
    times = plant["time_s"]
    if len(ts) != len(times) or times != [i * dt for i in range(len(times))]:
        return False
    hs = [_enthalpy(t, cfg["pressure_pa"]) for t in ts]
    for i, (state, heat, loss) in enumerate(zip(plant["heater_on"], plant["heater_j"],
                                                 plant["ambient_loss_j"], strict=True)):
        conductance = cfg["loss_w_per_k"]
        loss_bounds = sorted(conductance * (t - cfg["ambient_c"]) * dt for t in ts[i:i+2])
        if conductance:
            equilibrium = cfg["ambient_c"] + (cfg["heater_w"] if state else 0) / conductance
            low, high = sorted((ts[i], equilibrium))
            if not low - 1e-7 <= ts[i+1] <= high + 1e-7:
                return False
        if (heat != (cfg["heater_w"] * dt if state else 0)
                or not loss_bounds[0] - 1e-6 <= loss <= loss_bounds[1] + 1e-6
                or abs(cfg["water_mass_kg"] * (hs[i+1] - hs[i]) - heat + loss) >= 0.005):
            return False
    return len(plant["heater_on"]) == len(times) - 1


def _chem_errors(ions):
    mass_error = max(
        abs(ions[name] - initial) for name, initial in ions["input_mol_per_kg"].items()
    )
    # Gypsum dissolution produces Ca(2+), SO4(2-) and two waters.
    index = (
        ions["log_activity_ca"]
        + ions["log_activity_so4"]
        + 2 * ions["log_activity_water"]
        - ions["log_k"]
    )
    return mass_error, abs(ions["si_gypsum"] - index)


def _ions_valid(ions):
    mass, index = _chem_errors(ions)
    return (
        mass < 1e-9
        and index < 1e-8
        and abs(ions["temp_c"] - ions["requested_temp_c"]) < 1e-7
        and abs(ions["charge_pct"]) < 0.05
    )


def assess(inputs, parameters):
    plant, ions, measurement = inputs["thermal"], inputs["ions"], inputs["measurement"]
    cfg = plant["settings"]
    measured = [v / 1000 for v in measurement["milli_units"]]
    if (
        measurement["unit"] != "Cel"
        or measurement["time_s"] != plant["time_s"]
        or len(measured) != len(plant["time_s"])
    ):
        raise ValueError("Instrument unit or sampling grid differs from the control trajectory")
    replay = []
    state = False
    for value in measured[:-1]:
        state = _relay(value, cfg, state)
        replay.append(state)
    temperatures = plant["temperature_c"]
    late = [
        v for t, v in zip(plant["time_s"], temperatures, strict=True) if t >= cfg["settle_after_s"]
    ]
    mass_error, si_error = _chem_errors(ions)
    return {
        "water_report": {
            "time_s": plant["time_s"],
            "temperature_c": temperatures,
            "measured_c": measured,
            "heater_on": plant["heater_on"],
            "supplied_energy_j": sum(plant["heater_j"]),
            "loss_j": sum(plant["ambient_loss_j"]),
            "energy_residual_j": _energy_residual(plant),
            "max_control_error_k": max(abs(v - cfg["target_c"]) for v in late),
            "relay_mismatches": sum(
                a != b for a, b in zip(replay, plant["heater_on"], strict=True)
            ),
            "target_c": cfg["target_c"],
            "settle_after_s": cfg["settle_after_s"],
            "sample_temperature_c": ions["temp_c"],
            "si_gypsum": ions["si_gypsum"],
            "chemical_balance_error_mol_per_kg": mass_error,
            "si_residual": si_error,
            "charge_error_pct": ions["charge_pct"],
            "database_sha256": ions["database_sha256"],
        }
    }


def check(values, parameters):
    stage = parameters["stage"]
    if stage == "thermal":
        plant, signal = values["thermal"], values["signal"]
        return (
            _thermal_steps_valid(plant) and abs(_energy_residual(plant)) < 0.005
            and plant["time_s"] == signal["time_s"]
            and len(plant["heater_on"]) == len(plant["time_s"]) - 1
        )
    if stage == "chemistry":
        return _ions_valid(values["ions"])
    if stage == "assess":
        r = values["water_report"]
        return (
            abs(r["energy_residual_j"]) < 0.005
            and r["relay_mismatches"] == 0
            and r["supplied_energy_j"] > 0
            and r["max_control_error_k"] <= 0.65
            and abs(r["temperature_c"][-1] - r["sample_temperature_c"]) < 1e-7
            and r["chemical_balance_error_mol_per_kg"] < 1e-9
            and r["si_residual"] < 1e-8
            and abs(r["charge_error_pct"]) < 0.05
        )
    return False


def doctor():
    # IAPWS-IF97, revised release, region 1 Table 5, T=300 K, p=3 MPa.
    h = PropsSI("Hmass", "T", 300.0, "P", 3e6, FLUID) / 1000
    v = 1 / PropsSI("Dmass", "T", 300.0, "P", 3e6, FLUID)
    if not math.isclose(h, 115.331273, rel_tol=1e-8) or not math.isclose(
        v, 0.00100215168, rel_tol=1e-8
    ):
        raise ValueError("Water properties differ from the published IAPWS region 1 point")
    # No-loss heating for one thermostat interval has a prescribed enthalpy rise.
    adiabatic = {"water_mass_kg":2.0, "pressure_pa":101325.0, "ambient_c":20.0,
                 "target_c":50.0, "deadband_k":0.2, "heater_w":240.0, "loss_w_per_k":0.0,
                 "duration_s":10, "period_s":2, "settle_after_s":0, "volts_per_deg_c":0.04,
                 "resistance_ohm":1000.0, "capacitance_f":0.0001}
    trajectory = thermal({"settings":adiabatic,"initial_temperature":20.0}, {})["thermal"]
    input_energy = adiabatic["duration_s"] * adiabatic["heater_w"]
    stored_energy = adiabatic["water_mass_kg"] * (
        _enthalpy(trajectory["temperature_c"][-1], adiabatic["pressure_pa"])
        - _enthalpy(20.0, adiabatic["pressure_pa"]))
    if not (all(trajectory["heater_on"]) and abs(stored_energy - input_energy) < 0.005):
        raise ValueError("Adiabatic water heating does not reproduce the applied energy")
    # USGS example 2 specifies a phase switch between 25 and 75 C.
    example = Path(os.environ["PHREEQC_EXAMPLE2"])
    rows, database = _phree(example.read_text(), "ex2.sel")
    solutions = [row for row in rows if row.get("state") == "react"]
    if len(solutions) != 51:
        raise ValueError("Expected the 51-temperature run of PHREEQC example 2")
    cold, hot = solutions[0], solutions[-1]
    if not (
        float(cold["temp"]) == 25
        and float(hot["temp"]) == 75
        and abs(float(cold["si_gypsum"])) < 1e-6
        and float(cold["si_anhydrite"]) < -0.02
        and abs(float(hot["si_anhydrite"])) < 1e-6
        and float(hot["si_gypsum"]) < -0.02
    ):
        raise ValueError("USGS example 2 gypsum/anhydrite stability differs from its reference")
    return {"adiabatic_input_j": input_energy, "adiabatic_stored_j": stored_energy,
        "if97_h_kj_per_kg": h,
        "if97_volume_m3_per_kg": v,
        "phreeqc_ex2_sha256": hashlib.sha256(example.read_bytes()).hexdigest(),
        "equilibrium_rows": len(solutions),
        "database_sha256": database,
    }
