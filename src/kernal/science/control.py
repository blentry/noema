"""Two sampled feedback models and one shared integration step."""

from __future__ import annotations

import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.linalg import solve_continuous_are


MODELS = {
    "cartpole": {
        "subject": "cartpole",
        "initial": [0, 0, math.radians(5), 0],
        "cart_mass_kg": 0.6,
        "pole_mass_kg": 0.15,
        "length_m": 0.25,
        "gravity_m_s2": 9.81,
        "force_limit_n": 6,
    },
    "line_follower": {
        "subject": "line_follower",
        "initial": [0.05, math.radians(6)],
        "speed_m_s": 0.4,
        "offset_gain": 6,
        "heading_gain": 2.5,
        "yaw_rate_limit": 2,
    },
}


def _cartpole(model, sign):
    mass, pole, length, g = (
        model[key] for key in ("cart_mass_kg", "pole_mass_kg", "length_m", "gravity_m_s2")
    )
    A = np.array(
        [
            [0, 1, 0, 0],
            [0, 0, -pole * g / mass, 0],
            [0, 0, 0, 1],
            [0, 0, (mass + pole) * g / (mass * length), 0],
        ]
    )
    B = np.array([[0], [1 / mass], [0], [-1 / (mass * length)]])
    solution = solve_continuous_are(A, B, np.diag([5, 1, 30, 2]), [[0.8]])
    gain = (B.T @ solution / 0.8).ravel()

    def control(state):
        limit = model["force_limit_n"]
        return np.clip(-gain @ (state * [1, 1, sign, sign]), -limit, limit)

    def dynamics(z, force):
        _, velocity, angle, omega = z
        s, c = math.sin(angle), math.cos(angle)
        accel = (force + pole * s * (length * omega**2 - g * c)) / (mass + pole * s**2)
        return [velocity, accel, omega, (g * s - accel * c) / length]

    return control, dynamics


def _line_follower(model, sign):
    def control(z):
        limit = model["yaw_rate_limit"]
        return np.clip(
            -model["offset_gain"] * sign * z[0] - model["heading_gain"] * z[1], -limit, limit
        )

    def dynamics(z, command):
        return [model["speed_m_s"] * math.sin(z[1]), command]

    return control, dynamics


def rollout(model: dict, calibration: dict) -> dict:
    """Integrate the nonlinear plant while holding each controller command for 20 ms."""
    sign = calibration.get("sign")
    if type(sign) is not int or sign not in (-1, 1):
        raise ValueError("sensor_calibration requires sign equal to +1 or -1")
    factories = {"cartpole": _cartpole, "line_follower": _line_follower}
    control, dynamics = factories[model["subject"]](model, sign)
    state = np.asarray(model["initial"], dtype=float)
    path = [state.tolist()]
    for _ in range(250):
        command = control(state)
        result = solve_ivp(
            lambda t, z: dynamics(z, command), (0, 0.020), state, rtol=1e-9, atol=1e-11
        )
        if not result.success or not np.isfinite(result.y).all():
            raise ValueError("closed-loop integration failed")
        state = result.y[:, -1]
        path.append(state.tolist())
    return {"subject": model["subject"], "period_s": 0.020, "states": path}


def summarize(subject: str, trace: dict) -> dict:
    if trace.get("subject") != subject or trace.get("period_s") != 0.020:
        raise ValueError("trajectory subject or sample period differs from the target")
    states = np.asarray(trace["states"], dtype=float)
    dimension = 4 if subject == "cartpole" else 2
    if states.shape != (251, dimension) or not np.isfinite(states).all():
        raise ValueError("trajectory must cover all 251 finite sampled states")
    report = {
        "subject": subject,
        "samples": len(states),
        "period_s": 0.020,
        "peak_travel_m": float(np.max(np.abs(states[:, 0]))),
    }
    if subject == "cartpole":
        report["late_peak_deg"] = float(np.max(np.abs(np.degrees(states[150:, 2]))))
    else:
        report["late_peak_m"] = float(np.max(np.abs(states[150:, 0])))
    return report
