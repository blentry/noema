"""Reference-data fit in the published pressure-to-volume direction."""

from hashlib import sha256

import numpy as np
from scipy.optimize import least_squares

MISRA_DATA_DIGEST = "8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974"
MISRA_REFERENCE = {
    "b1": 238.94212918,
    "b2": 0.00055015643181,
    "rss": 0.12455138894,
    "b1_sd": 2.7070075241,
    "b2_sd": 0.0000072668688436,
}


def fit_misra(data: bytes) -> dict:
    data = data.replace(b"\r\n", b"\n")
    if sha256(data).hexdigest() != MISRA_DATA_DIGEST:
        raise ValueError("Misra1a input differs from the NIST observations")
    # The dataset declares y (volume) first, then x (pressure).
    y, x = np.loadtxt(data.split(b"Data:   y               x\n")[1].splitlines()).T

    def residual(parameters):
        b1, b2 = parameters
        return -b1 * np.expm1(-b2 * x) - y

    def jacobian(parameters):
        b1, b2 = parameters
        return np.column_stack((-np.expm1(-b2 * x), b1 * x * np.exp(-b2 * x)))

    fit = least_squares(
        residual, [500, 0.0001], jac=jacobian, method="lm", ftol=1e-14, xtol=1e-14, gtol=1e-14
    )
    if not fit.success or np.linalg.matrix_rank(fit.jac) != 2:
        raise ValueError("Misra1a fit failed to converge with full-rank Jacobian")
    rss = float(fit.fun @ fit.fun)
    cov = rss / (len(x) - 2) * np.linalg.inv(fit.jac.T @ fit.jac)
    sd = np.sqrt(np.diag(cov))
    return {
        "b1": float(fit.x[0]),
        "b2": float(fit.x[1]),
        "rss": rss,
        "b1_sd": float(sd[0]),
        "b2_sd": float(sd[1]),
        "samples": len(x),
        "input_property": "pressure",
        "output_property": "volume",
        "data_sha256": MISRA_DATA_DIGEST,
        "parameter_covariance": cov.tolist(),
        "covariance_scope": "local asymptotic approximation, fixed x and iid response errors",
    }


def run(inputs, parameters):
    return {"report": fit_misra(inputs["observations"])}
