"""Fit the NIST Misra1a snapshot and check both parameters and residual sum of squares."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares


DEFAULT_DATA = Path(__file__).resolve().parents[5] / "library/kernal_library/misra/Misra1a.dat"


def check_misra(source=DEFAULT_DATA):
    contents = source.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(contents).hexdigest()
    if digest != "8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974":
        raise ValueError(f"Unexpected normalized NIST source: {digest}")
    samples = np.loadtxt(contents.split(b"Data:   y               x\n")[1].splitlines())
    y, x = samples.T

    def residual(parameters):
        amplitude, rate = parameters
        return -amplitude * np.expm1(-rate * x) - y

    def jacobian(parameters):
        amplitude, rate = parameters
        return np.column_stack((-np.expm1(-rate * x), amplitude * x * np.exp(-rate * x)))

    fit = least_squares(residual, [500, 0.0001], jac=jacobian, method="lm", ftol=1e-14, xtol=1e-14, gtol=1e-14)
    rss = float(fit.fun @ fit.fun)
    observed = [*fit.x.tolist(), rss]
    np.testing.assert_allclose(observed, [238.94212918, 0.00055015643181, 0.12455138894], rtol=1e-8, atol=0)
    return {"samples": len(y), "parameter_values": fit.x.tolist(), "rss": rss, "normalized_data_sha256": digest}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("material", type=Path, nargs="?", default=DEFAULT_DATA)
    args = parser.parse_args()
    print(json.dumps(check_misra(args.material), indent=2))
