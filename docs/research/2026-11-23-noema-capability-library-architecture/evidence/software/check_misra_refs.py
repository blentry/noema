"""Check the saved numerical evidence against its original source records offline."""
from hashlib import sha256
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    provenance = json.loads((HERE / "misra1a.provenance.json").read_text())
    epoch = json.loads((HERE / "misra1a.epoch.json").read_text())
    results = json.loads((HERE / "misra1a.result.json").read_text())
    data = HERE.parents[4] / provenance["repository_file"]
    source = sha256(data.read_bytes()).hexdigest()
    assert source == results["normalized_data_sha256"]
    assert "sha256:" + source == provenance["repository_file_ref"] == epoch["data_ref"]
    assert "sha256:" + sha256((HERE / "misra1a.py").read_bytes()).hexdigest() == epoch["implementation_ref"]
    assert results["samples"] == provenance["observation_count"]
    observed = dict(zip(("b1", "b2"), results["parameter_values"], strict=True), rss=results["rss"])
    assert all(math.isclose(v, float(provenance["certified"][k]), rel_tol=1e-8) for k, v in observed.items())
    print("Verified Misra1a data, implementation and saved fit against the NIST references.")


if __name__ == "__main__":
    main()
