"""Restore and evaluate an exact source snapshot in a short-lived MMT worker."""

import base64
import hashlib
import tempfile
import time
from copy import deepcopy
from pathlib import Path

from .mmt_runtime import load_runtime
from .mmt_worker import MMTWorkerClient
from .state import ResearchError


def digest(value):
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def merge_files(*groups):
    merged = {}
    for group in groups:
        for item in group:
            key = item["archive"], item["path"]
            if key in merged and merged[key]["sha256"] != item["sha256"]:
                raise ResearchError("source_snapshot_conflict: " + "/".join(key))
            merged[key] = item
    return list(merged.values())


def archives_for(files):
    ids = {f["archive"] for f in files}
    dependencies = {name: set() for name in ids}
    for item in files:
        if item["path"] == "META-INF/MANIFEST.MF":
            text = base64.b64decode(item["bytes_base64"]).decode("utf-8")
            for line in text.splitlines():
                if line.startswith("dependencies:"):
                    dependencies[item["archive"]].update(
                        name.strip() for name in line.split(":", 1)[1].split(",")
                        if name.strip() in ids and name.strip() != item["archive"])
    order = []
    while len(order) < len(ids):
        ready = sorted(name for name in ids - set(order) if dependencies[name] <= set(order))
        if not ready:
            raise ResearchError("cyclic archive manifest dependencies")
        order.extend(ready)
    return [{"id": x, "path": "archives/" + x} for x in order]


class SemanticSession:
    def __init__(self, files, deadline, record):
        self.files, self.deadline, self.record = files, deadline, record
        self.worker = None
        self.temp = None

    def remaining(self):
        ms = int((self.deadline - time.monotonic()) * 1000)
        if ms < 1:
            raise TimeoutError("research execution budget exhausted")
        return ms

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="noema-adoption-")
        try:
            root = Path(self.temp.name)
            expected = {}
            for item in self.files:
                raw = base64.b64decode(item["bytes_base64"], validate=True)
                if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                    raise ResearchError("saved source digest mismatch")
                relative = "archives/" + item["archive"] + "/" + item["path"]
                dest = root / relative
                if not dest.resolve().is_relative_to(root):
                    raise ResearchError("invalid source path")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw)
                expected[relative] = item["sha256"]
            runtime = load_runtime()
            self.record["runtime"] = {k: runtime[k] for k in (
                "mmt_version", "mmt_sha256", "worker_sha256", "lf_commit", "java_version")}
            self.worker = MMTWorkerClient(root, timeout_seconds=self.remaining() / 1000, runtime=runtime)
            loaded = self.rpc("workspace.load", {"archives": archives_for(self.files)})
            if {f["path"]: f["sha256"] for f in loaded["input_refs"]} != expected:
                raise ResearchError("worker input closure differs from saved bytes")
            self.locations = loaded["uri_source_map"]
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def rpc(self, method, params):
        self.worker.timeout_seconds = self.remaining() / 1000
        entry = {"method": method, "params": deepcopy(params)}
        self.record.setdefault("worker", []).append(entry)
        response = self.worker.request(method, params)
        entry["response"] = response
        if response.get("operation_status") != "completed":
            raise ResearchError(str(response.get("diagnostics", [])))
        return response

    def translate(self, theory, *, ref=None, term=None):
        return self.rpc("fragment.translate", {"theory": theory, "fragment": "QF_LIA",
                        **({"term_ref": ref} if ref else {"term": term})})

    def instantiate(self, theory, term, bindings, names):
        return self.rpc("term.instantiate", {"theory": theory, "term": term,
            "bindings": bindings, "context": [{"name": n, "type": "Int"} for n in names]})

    def __exit__(self, *_):
        if self.worker:
            self.worker.timeout_seconds = min(self.worker.timeout_seconds, 2)
            self.record["stderr"] = self.worker.stderr_tail()
            self.worker.close()
        if self.temp:
            self.temp.cleanup()
