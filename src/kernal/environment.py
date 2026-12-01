"""Identify the runtime and the actual dependencies of a selected implementation."""

from functools import lru_cache
from hashlib import file_digest
from importlib import metadata
import os
from pathlib import Path
import platform
import shutil


def runtime_environment():
    return {"python": platform.python_version()}


@lru_cache(maxsize=1024)
def _hash_file(path, identity):
    with open(path, "rb") as stream:
        return "sha256:" + file_digest(stream, "sha256").hexdigest()


def _fingerprint(path):
    if path:
        try:
            path = Path(path).resolve(strict=True)
            stat = path.stat()
            return _hash_file(path, (stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_size))
        except (OSError, RuntimeError):
            pass
    return None


def _binding_dependencies(binding):
    declared = binding.get("dependencies", {})
    result = {}
    for package in sorted(set(binding.get("packages", {})) | set(declared.get("packages", []))):
        try:
            result["package:" + package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            result["package:" + package] = None
    for name in declared.get("executables", []):
        result["executable:" + name] = _fingerprint(shutil.which(name))
    for name, default in declared.get("environment_executables", {}).items():
        result["executable:" + name] = _fingerprint(shutil.which(os.environ.get(name, default)))
    for name in declared.get("environment_files", []):
        result["environment_file:" + name] = _fingerprint(os.environ.get(name))
    for path in declared.get("files", []):
        result["file:" + path] = _fingerprint(path)
    return result


def dependency_manifest(store, component_ref, realization_id, checker_ref=None):
    """Capture only the selected realization's declared dependencies, with their roles."""
    component = store.get(component_ref)
    impl = next(r for r in component["realizations"] if r["id"] == realization_id)
    result = {"component_ref": component_ref, "realization_id": realization_id}
    if impl["kind"] == "bound":
        binding = impl["binding"]
        result["implementation"] = {
            "source_ref": impl["executor_digest"],
            "modules": binding.get("modules", {}),
            "dependencies": _binding_dependencies(binding),
            "python": platform.python_version(),
        }
    elif impl["kind"] == "data":
        result["material"] = impl["blob_ref"]
    else:
        result["children"] = {}
        for pin in impl["children"]:
            child = store.get(pin["digest"])
            for realization in child["realizations"]:
                if pin.get("realization_id", realization["id"]) == realization["id"]:
                    key = pin["call_id"] + "/" + realization["id"]
                    result["children"][key] = dependency_manifest(
                        store, pin["digest"], realization["id"]
                    )
    checks = {
        p["check_ref"]
        for p in (
            *component["contract"]["pre"],
            *component["contract"]["post"],
            *impl.get("constraints", []),
        )
    }
    if checker_ref:
        checks.add(checker_ref)
    from .python_binding import checker_entry

    result["checks"] = {}
    for check in sorted(checks):
        if check.startswith("urn:noema:check:sha256:"):
            source, _, _, binding = checker_entry(store, check.removeprefix("urn:noema:check:"))
            result["checks"][check] = {
                "source_ref": source,
                "modules": binding.get("modules", {}),
                "dependencies": _binding_dependencies(binding),
            }
        else:
            result["checks"][check] = {
                "source_ref": _fingerprint(Path(__file__).with_name("execution.py"))
            }
            if check in {
                "urn:noema:check:output.interval",
                "urn:noema:check:population.success_fraction",
            }:
                result["checks"][check]["method_ref"] = _fingerprint(
                    Path(__file__).with_name("coverage.py")
                )
    return result
