"""Resolve Misra1a entry, checker, material and fixture byte references offline."""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT.parents[2] / "src/kernal/datasets/Misra1a.dat"
EXAMPLES = ROOT / "examples"
SOFTWARE = ROOT / "evidence/software"


def digest(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def main():
    files = [DATA, SOFTWARE / "misra1a.py", *SOFTWARE.glob("misra1a.*.json"),
             *EXAMPLES.glob("*/misra1a*.valid.json")]
    sources = {digest(path): path for path in files}

    def verify_refs(value):
        if isinstance(value, str) and value.startswith("sha256:"):
            if value not in sources:
                raise ValueError(f"Unresolved evidence or artifact: {value}")
        elif isinstance(value, dict):
            for child in value.values():
                verify_refs(child)
        elif isinstance(value, list):
            for child in value:
                verify_refs(child)

    for path in files:
        if path.suffix == ".json":
            verify_refs(read(path))
    content = read(EXAMPLES / "entry/misra1a-data.valid.json")
    capability = read(EXAMPLES / "entry/misra1a-fit.valid.json")
    goal = read(EXAMPLES / "goal/misra1a.valid.json")
    payload = capability["payload"]
    if sources[content["payload"]["blob_ref"]] != DATA:
        raise ValueError("Misra1a content does not resolve to the pinned material")
    if dict(content["payload"]["output"], direction="in") != payload["inputs"][0]:
        raise ValueError("Data output does not match the fit input")
    if goal["outputs"] != payload["outputs"]:
        raise ValueError("Fit and goal outputs differ")
    assurance = read(sources[capability["judgment_refs"][0]])
    if assurance["judgment"]["grade"] < goal["acceptance"][0]["min_grade"]:
        raise ValueError("Evidence grade below goal")
    reference = goal["acceptance"][0]["parameters"]
    result = read(sources[assurance["evidence"][0]["blob_ref"]])
    for metric, observed in zip(("b1", "b2", "rss"), [*result["parameter_values"], result["rss"]], strict=True):
        certified = float(reference[metric])
        if abs(observed / certified - 1) > float(reference["relative_tolerance"]):
            raise ValueError(f"Recorded {metric} differs from the certified result")
    print(f"Resolved {len(sources)} files and verified the Misra1a goal against the recorded fit.")


if __name__ == "__main__":
    main()
