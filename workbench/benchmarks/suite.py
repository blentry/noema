"""Offline scientific and software reference checks for the installed toolchain."""

from __future__ import annotations

import json
import math
import tarfile
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from kernal_library.affine_calibration import affine_estimation
from kernal_library.integer_programs import functions as int_function
from kernal_library.misra.fit import fit_misra
from workbench import environment

ROOT = environment.ROOT
MANIFEST = environment.WORKBENCH_ROOT / "benchmarks/sources.json"


def _sha(data):
    return sha256(data).hexdigest()


def _manifest():
    records = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {record["id"]: record for record in records}


def _fit_cases(records):
    output = []
    for case_id in ("nist-stard-norris", "nist-stard-misra1a"):
        entry = records[case_id]
        path = ROOT / entry["repository_file"]
        raw = path.read_bytes()
        if _sha(raw) != entry["sha256"]:
            raise ValueError(f"{case_id}: source data digest mismatch")
        if case_id.endswith("norris"):
            text = raw.decode("ascii")
            data = []
            for line in text.split("Data:       y          x", 1)[1].splitlines():
                fields = line.split()
                if len(fields) == 2:
                    y, x = fields
                    data.append({"id": str(len(data)), "x": x, "y": y})
            statistics = text.split("Certified Regression Statistics", 1)[1]
            intercept = re_value(statistics, r"B0\s+([-0-9.]+)")
            slope = re_value(statistics, r"B1\s+([-0-9.]+)")
            rss = re_value(text, r"Residual\s+34\s+([-0-9.]+)")
            fitted = affine_estimation.least_squares(data)
            certificate = affine_estimation.check_least_squares(data, fitted)
            tolerance = Fraction(entry["oracle"]["absolute_tolerance"])
            observed = {
                "intercept": Fraction(fitted["intercept"]),
                "slope": Fraction(fitted["slope"]),
                "rss": Fraction(certificate["objective"]),
            }
            expected = {"intercept": intercept, "slope": slope, "rss": rss}
            if len(data) != entry["oracle"]["observations"] or any(
                abs(observed[key] - expected[key]) >= tolerance for key in observed
            ):
                raise AssertionError("Norris fit differs from the published certified values")
            output.append(
                {
                    "case": case_id,
                    "status": "pass",
                    "observations": len(data),
                    "estimate": {key: str(value) for key, value in observed.items()},
                    "oracle": entry["oracle"],
                    "basis": "NIST certified regression values and exact rational calculation",
                }
            )
        else:
            result = fit_misra(raw)
            reference = entry["oracle"]
            if result["samples"] != reference["observations"] or any(
                not math.isclose(
                    result[key], reference[key], rel_tol=reference["relative_tolerance"]
                )
                for key in ("b1", "b2", "rss")
            ):
                raise AssertionError("Misra1a fit differs from the NIST certified values")
            output.append(
                {
                    "case": case_id,
                    "status": "pass",
                    "observations": result["samples"],
                    "estimate": {key: result[key] for key in ("b1", "b2", "rss")},
                    "oracle": reference,
                    "basis": "NIST certified values; fixed source digest and numerical tolerance",
                }
            )
    return output


def re_value(text, pattern):
    import re

    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Missing certified reference matching {pattern}")
    return Fraction(match.group(1))


def _schemas(records, cache):
    suite = records["json-schema-suite"]
    results = []
    for group in suite["groups"]:
        source = records[group["file_id"]]
        raw = (cache / source["cache_file"]).read_bytes()
        if _sha(raw) != source["sha256"]:
            raise ValueError(f"{group['id']}: pinned test-suite file digest mismatch")
        content = json.loads(raw)
        groups = content if isinstance(content, list) else content.get("tests", [])
        spec = next(
            (item for item in groups if item.get("description") == group["description"]),
            None,
        )
        if spec is None:
            raise ValueError(f"Upstream test group disappeared: {group['description']}")
        Draft202012Validator.check_schema(spec["schema"])
        for name in group["tests"]:
            item = next((test for test in spec["tests"] if test["description"] == name), None)
            if item is None:
                raise ValueError(f"Upstream test disappeared: {name}")
            try:
                Draft202012Validator(spec["schema"]).validate(item["data"])
                observed = True
            except ValidationError:
                observed = False
            if observed is not item["valid"]:
                raise AssertionError(f"Schema mismatch for {group['id']}: {name}")
            results.append(
                {
                    "case": group["id"],
                    "example": name,
                    "expected_valid": item["valid"],
                    "status": "pass",
                }
            )
    license_entry = records["json-schema-test-suite-license"]
    license_bytes = (cache / license_entry["cache_file"]).read_bytes()
    if (
        _sha(license_bytes) != license_entry["sha256"]
        or b"Permission is hereby granted" not in license_bytes
    ):
        raise ValueError("Pinned JSON Schema Test Suite MIT license is unavailable or changed")
    return results


def _formal_counterexample():
    spec = json.loads((ROOT / "examples/science/clamp.json").read_text())["spec"]
    correct = "def clamp(x, lo, hi):\n    return lo if x < lo else hi if x > hi else x\n"
    wrong = "def clamp(x, lo, hi):\n    return x\n"
    valid, valid_query, _ = int_function.verify_source(
        spec, correct, spec["name"], spec["parameters"], 5000
    )
    invalid, query, witness = int_function.verify_source(
        spec, wrong, spec["name"], spec["parameters"], 5000
    )
    if valid != "verified" or valid_query["result"] != "unsat":
        raise AssertionError(
            "cvc5 did not establish the correct clamp in the declared integer domain"
        )
    if invalid != "refuted" or query["result"] != "sat" or witness is None:
        raise AssertionError("cvc5 did not refute the incorrect clamp with a witness")
    values = {key: int(value["decimal"]) for key, value in witness.items()}
    expected = max(values["lo"], min(values["hi"], values["x"]))
    if values["lo"] > values["hi"] or expected == values["x"]:
        raise AssertionError("cvc5 witness is not a counterexample to the incorrect implementation")
    return {
        "case": "cvc5-clamp",
        "status": "pass",
        "correct_result": valid_query["result"],
        "incorrect_result": query["result"],
        "counterexample": values,
        "basis": "Solver-produced integer counterexample independently re-evaluated",
    }


def _iapws(records, cache):
    from CoolProp.CoolProp import PropsSI

    entry = records["iapws-if97-r7-97-2012"]
    raw = (cache / entry["cache_file"]).read_bytes()
    if _sha(raw) != entry["sha256"]:
        raise ValueError("IAPWS reference document digest mismatch")
    ref = entry["oracle"]
    enthalpy = (
        PropsSI("Hmass", "T", ref["temperature_k"], "P", ref["pressure_pa"], "IF97::Water") / 1000
    )
    volume = 1 / PropsSI("Dmass", "T", ref["temperature_k"], "P", ref["pressure_pa"], "IF97::Water")
    tolerance = ref["relative_tolerance"]
    if not math.isclose(enthalpy, ref["enthalpy_kj_per_kg"], rel_tol=tolerance):
        raise AssertionError("CoolProp IF97 enthalpy differs from IAPWS Table 5")
    if not math.isclose(volume, ref["volume_m3_per_kg"], rel_tol=tolerance):
        raise AssertionError("CoolProp IF97 specific volume differs from IAPWS Table 5")
    return {
        "case": entry["id"],
        "status": "pass",
        "enthalpy_kj_per_kg": enthalpy,
        "specific_volume_m3_per_kg": volume,
        "basis": "IAPWS R7-97(2012), Table 5 Region 1",
    }


def _phreeqc(records, cache):
    entry = records["usgs-phreeqc-3.8.6-17100"]
    archive_path = cache / entry["cache_file"]
    if _sha(archive_path.read_bytes()) != entry["sha256"]:
        raise ValueError("PHREEQC release archive digest mismatch")
    members = entry["members"]
    with tarfile.open(archive_path) as archive:
        for member in members.values():
            raw = archive.extractfile("phreeqc-3.8.6-17100/" + member["path"]).read()
            if _sha(raw) != member["sha256"]:
                raise ValueError(f"PHREEQC source member changed: {member['path']}")
    environment.activate()
    prefix = environment.PREFIX / "share/doc/phreeqc"
    executable = environment.PREFIX / "bin/phreeqc"
    if not executable.is_file():
        raise FileNotFoundError("Run python3 scripts/setup-workbench.py install first")
    database = Path(environment.os.environ.get("PHREEQC_DATABASE", prefix / "database/phreeqc.dat"))
    example = Path(environment.os.environ.get("PHREEQC_EXAMPLE2", prefix / "examples/ex2"))
    if (
        _sha(database.read_bytes()) != members["database"]["sha256"]
        or _sha(example.read_bytes()) != members["example"]["sha256"]
    ):
        raise ValueError("Installed PHREEQC database/example differ from the pinned distribution")
    from kernal_library.thermostatic_loop.simulate import _phree

    rows, _ = _phree(example.read_text(), "ex2.sel")
    reacting = [row for row in rows if row["state"] == "react"]
    reference = entry["oracle"]
    cold, hot = reacting[0], reacting[-1]
    transition = next(
        float(row["temp"])
        for row in reacting
        if abs(float(row["si_anhydrite"])) <= reference["saturation_tolerance"]
        and float(row["si_gypsum"]) < -reference["saturation_tolerance"]
    )
    if (
        len(reacting) != reference["reacting_temperature_steps"]
        or float(cold["temp"]) != reference["cold_c"]
        or float(hot["temp"]) != reference["hot_c"]
        or abs(float(cold["si_gypsum"])) > reference["saturation_tolerance"]
        or abs(float(hot["si_anhydrite"])) > reference["saturation_tolerance"]
        or not reference["transition_c_range"][0]
        <= transition
        <= reference["transition_c_range"][1]
    ):
        raise AssertionError(
            "PHREEQC official Example 2 differs from the pinned phase-transition oracle"
        )
    return {
        "case": entry["id"],
        "status": "pass",
        "reacting_steps": len(reacting),
        "phase_transition_c": transition,
        "basis": "USGS Example 2 and pinned database/source notice",
    }


def doctor():
    """Run without network access. Acquire public sources first with the workbench fetch command."""
    entries = _manifest()
    cache = environment.CACHE / "data"
    required = [r["cache_file"] for r in entries.values() if r.get("cache_file")]
    missing = [name for name in required if not (cache / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "Run python3 scripts/setup-workbench.py fetch first. Missing: " + ", ".join(missing)
        )
    cases = _fit_cases(entries)
    cases.extend(_schemas(entries, cache))
    cases.append(_formal_counterexample())
    cases.append(_iapws(entries, cache))
    cases.append(_phreeqc(entries, cache))
    return {
        "suite": "pinned-local-engineering-benchmarks",
        "status": "pass",
        "checks": cases,
        "source_manifest_sha256": _sha(MANIFEST.read_bytes()),
        "fixture_digests": {
            key: entries[key]["sha256"] for key in ("nist-stard-norris", "nist-stard-misra1a")
        },
    }


if __name__ == "__main__":
    print(json.dumps(doctor(), indent=2, sort_keys=True, allow_nan=False))
