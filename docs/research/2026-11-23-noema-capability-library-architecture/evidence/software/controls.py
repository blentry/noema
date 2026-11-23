"""Sample-and-hold simulation and independent NIST regression fixtures."""

import json
import math

import numpy as np
import scipy
from scipy.integrate import solve_ivp
from scipy.linalg import solve_continuous_are
from misra1a import check_misra


def simulate(initial, control, dynamics, rtol):
    state = np.asarray(initial)
    path = [state.copy()]
    for _ in range(250):
        command = control(state)
        result = solve_ivp(
            lambda time, z: dynamics(z, command),
            (0, 0.020), state, rtol=rtol, atol=rtol / 100,
        )
        if not result.success:
            raise RuntimeError(result.message)
        state = result.y[:, -1]
        path.append(state)
    return np.asarray(path)


def cart_pole(sign, tolerance):
    cart_mass, pole_mass, length, gravity = 0.6, 0.15, 0.25, 9.81
    plant = np.array([
        [0, 1, 0, 0],
        [0, 0, -pole_mass * gravity / cart_mass, 0],
        [0, 0, 0, 1],
        [0, 0, (cart_mass + pole_mass) * gravity / (cart_mass * length), 0],
    ])
    actuator = np.array([[0], [1 / cart_mass], [0], [-1 / (cart_mass * length)]])
    solution = solve_continuous_are(plant, actuator, np.diag([5, 1, 30, 2]), [[0.8]])
    gain = (actuator.T @ solution / 0.8).ravel()

    def control(z):
        observed = z * np.array([1, 1, sign, sign])
        return np.clip(-gain @ observed, -6, 6)

    def dynamics(z, force):
        _, v, angle, omega = z
        s, c = math.sin(angle), math.cos(angle)
        accel = (force + pole_mass * s * (length * omega**2 - gravity * c)) / (cart_mass + pole_mass * s**2)
        return [v, accel, omega, (gravity * s - accel * c) / length]

    path = simulate([0, 0, math.radians(5), 0], control, dynamics, tolerance)
    angle = float(np.max(np.abs(np.degrees(path[150:, 2]))))
    travel = float(np.max(np.abs(path[:, 0])))
    return {"late_peak_deg": angle, "peak_cart_m": travel, "accepted": angle <= 0.5 and travel <= 0.20}


def line_follower(sign, tolerance):
    def control(z):
        offset, heading = z
        return np.clip(-6 * sign * offset - 2.5 * heading, -2, 2)

    def dynamics(z, yaw_rate):
        return [0.4 * math.sin(z[1]), yaw_rate]

    path = simulate([0.05, math.radians(6)], control, dynamics, tolerance)
    late = float(np.max(np.abs(path[150:, 0])))
    peak = float(np.max(np.abs(path[:, 0])))
    return {"late_peak_m": late, "peak_offset_m": peak, "accepted": late <= 0.005 and peak <= 0.070}


def check_direction(run, metric):
    nominal = run(1, 1e-9)
    tight = run(1, 1e-11)
    negative = run(-1, 1e-9)
    delta = abs(nominal[metric] - tight[metric])
    if not nominal["accepted"] or negative["accepted"] or delta > 1e-7:
        raise RuntimeError(f"Unexpected direction or tolerance result: {nominal}, {negative}, {delta}")
    return {"nominal": nominal, "reversed_observation": negative, "tighter_solver_metric_delta": delta}


if __name__ == "__main__":
    print(json.dumps({
        "numpy": np.__version__, "scipy": scipy.__version__, "sample_period_s": 0.020, "samples": 251,
        "cart_pole": check_direction(cart_pole, "late_peak_deg"),
        "line_follower": check_direction(line_follower, "late_peak_m"),
        "misra1a": check_misra(),
    }, indent=2))
