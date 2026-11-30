"""Terms explicitly registered by protocol and execution tests."""

import hashlib
import json

from kernal.api import dispatch
from kernal.store import digest


TYPE = "urn:noema:type:"

ARTIFACTS = {
    "measured_width": ("Measured width", "A numeric width from one sample.", "json"),
    "voltmeter": ("Voltmeter result", "A reading supplied by a voltmeter.", "json"),
    "unavailable": ("Unproduced test result", "A declared type for which the test library has no producer.", "json"),
    "unavailable_result": ("Unproduced result", "A declared type for which the test library has no producer.", "json"),
    "text": ("Plain test text", "UTF-8 text handed to a test component.", "bytes"),
    "square_area": ("Square area", "The area of one square.", "json"),
    "comparison": ("Comparison result", "A result comparing two test values.", "json"),
    "velocity_report": ("Velocity report", "A test report for velocity.", "json"),
    "new_calibration": ("Test calibration", "A calibration document used by a planning test.", "json"),
    "load": ("Test load", "A load used by a field compatibility test.", "json"),
}


def package(artifacts=(), subject_types=(), resources=()):
    terms = [
        {
            "id": TYPE + name,
            "kind": "artifact_type",
            "label": ARTIFACTS[name][0],
            "definition": ARTIFACTS[name][1],
            "example": ARTIFACTS[name][1],
            "encoding": ARTIFACTS[name][2],
        }
        for name in sorted(set(artifacts))
    ]
    for name in sorted(set(subject_types)):
        identifier = "urn:noema:subject:" + name
        terms.append({
            "id": identifier,
            "kind": "subject_type",
            "label": name.replace("_", " "),
            "definition": f"A subject used by the {name} test.",
            "example": f"One {name} test object.",
        })
    for name in sorted(set(resources)):
        identifier = "urn:noema:resource:" + name
        terms.append({
            "id": identifier,
            "kind": "resource",
            "label": name.replace("_", " "),
            "definition": f"A fixed resource used by the {name} test.",
            "example": f"The {name} fixture.",
        })
    canonical = json.dumps(terms, sort_keys=True, separators=(",", ":"))
    suffix = hashlib.sha256(canonical.encode()).hexdigest()[:20]
    return {
        "schema": "noema.package/3",
        "id": f"urn:noema:test-vocabulary:{suffix}",
        "version": "1.0.0",
        "vocabulary": {"prefixes": {}, "terms": terms, "mappings": []},
    }


def register(workspace, *, artifacts=(), subject_types=(), resources=(), base=None):
    package_doc = package(artifacts, subject_types, resources)
    request = {
        "action": "register",
        "mode": "package",
        "payload": {"package": package_doc},
        "request_key": digest(package_doc),
    }
    result = dispatch(workspace, request, base)
    if "error" in result:
        raise AssertionError(f"Cannot register test vocabulary: {result['error']}")
    return result["result"]["package_ref"]
