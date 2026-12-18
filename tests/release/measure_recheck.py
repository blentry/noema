"""Compare recheck results and I/O with only the read caches disabled."""

import json
from pathlib import Path
from unittest.mock import patch

from noema import evidence
from noema.model import digest
from tests.process.test_recheck_io import RecheckIOTests, measure_reads


class UncachedReview(evidence._Review):
    """Experimental control using the same current validation rules."""

    def object(self, reference):
        self.available(reference)
        self.ledger.get(reference)

    def file_digest(self, path):
        return digest(Path(path).read_bytes())

    def snapshot(self, detail):
        self.snapshots.pop(detail["record"], None)
        return super().snapshot(detail)


def counts(metrics, ledger):
    objects = {path for path in metrics["files"] if Path(path).parent == ledger.objects}
    return {
        "select_queries": len(metrics["queries"]),
        "returned_rows": metrics["rows"],
        "returned_row_bytes": metrics["row_bytes"],
        "object_reads": sum(metrics["objects"].values()),
        "object_bytes": sum(metrics["file_bytes"][path] for path in objects),
        "fixed_file_reads": sum(count for path, count in metrics["files"].items()
                                if path not in objects),
        "fixed_file_bytes": sum(count for path, count in metrics["file_bytes"].items()
                                if path not in objects),
        "checksum_calls": metrics["hash_calls"],
        "checksum_bytes": metrics["hash_bytes"],
    }


def compare(ledger, run, **parameters):
    with (patch.object(evidence, "_Review", UncachedReview),
          measure_reads(ledger) as before):
        expected = evidence.recheck(ledger, run, **parameters)
    with measure_reads(ledger) as after:
        actual = evidence.recheck(ledger, run, **parameters)
    if actual != expected:
        raise AssertionError("Cached and uncached reassessments differ")
    return {"result_equivalent": True, "result_digest": digest(actual),
            "verdicts": [finding["verdict"] for finding in actual["now"]],
            "integrity": actual["integrity"],
            "uncached": counts(before, ledger), "cached": counts(after, ledger)}


def main():
    fixture = RecheckIOTests()
    fixture.setUp()
    try:
        run = fixture.start()
        other = fixture.start("reuse")
        ledger = fixture.ledger
        citation = {"run": other,
                    "support": evidence.support_identity(ledger.findings(other)[0])}
        with (patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")),
              patch("noema.drivers.identity", side_effect=AssertionError("Runtime probe"))):
            results = {
                "nested_repeated_shared_material": compare(ledger, run),
                "cross_run_citation": compare(ledger, run, additional=[citation]),
                "repeated_citation": compare(ledger, run, additional=[citation] * 8),
                "withdrawn_material": compare(ledger, run, withdrawn=[fixture.raw]),
                "withdrawn_event": compare(ledger, run, withdrawn=[
                    ledger.findings(run)[0]["evidence"][0]["event"]]),
            }
            material = ledger.objects / fixture.raw.removeprefix("sha256:")
            material.write_bytes(b"corrupt material")
            results["corrupt_material"] = compare(ledger, run)
            material.write_bytes(b"raw")
            snapshot = ledger.frames(run)["$program"]
            child = next(item for item in snapshot["components"].values()
                         if item["id"] == "urn:test:io-checks")
            (Path(child["directory"]) / "checks.py").write_bytes(b"changed checker")
            results["changed_checker"] = compare(ledger, run)
        print(json.dumps({"measurement": "Single-assessment read work, current validation rules",
                          "scenarios": results}, indent=2, sort_keys=True))
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
