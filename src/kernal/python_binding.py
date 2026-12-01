"""Call a Python entry point with its content-addressed source dependencies."""

import builtins
import json
from inspect import Parameter, signature
from contextlib import redirect_stdout
from importlib import metadata
import platform
import sys
from types import ModuleType

from .store import Problem


def validate_sources(store, realization):
    binding = realization["binding"]
    if binding.get("type") != "python" or not binding.get("function", "run").isidentifier():
        raise Problem("invalid_request", "Expected a Python entry point")
    store.read(realization["executor_digest"])
    for name, ref in binding.get("modules", {}).items():
        if not name.isidentifier():
            raise Problem("invalid_request", f"Expected a local module name: {name}")
        store.read(ref)


def call(store, source_ref, name, inputs, parameters, binding=None, *, action_key=None):
    """Execute local relative imports from this invocation's pinned bytes."""
    binding = binding or {}
    if binding.get("python", platform.python_version()) != platform.python_version():
        raise Problem("environment", "Python version differs from the binding")
    for dist, version in binding.get("packages", {}).items():
        try:
            installed = metadata.version(dist)
        except metadata.PackageNotFoundError:
            installed = None
        if installed != version:
            raise Problem("environment", f"{dist}: expected {version}, found {installed}")

    sources = binding.get("modules", {})
    package = ModuleType("component")
    package_name = f"component_{source_ref[7:]}_{id(package):x}"
    package.__name__ = package_name
    package.__path__ = []
    package.__package__ = package_name
    modules = {}

    def load(module_name, ref):
        if module_name in modules:
            return modules[module_name]
        module = ModuleType(f"{package_name}.{module_name}")
        modules[module_name] = module
        setattr(package, module_name, module)
        module.__file__ = str(store.objects / ref[7:])
        module.__package__ = package_name
        module.__dict__["__builtins__"] = {**vars(builtins), "__import__": import_local}
        # Some standard decorators resolve a class's defining module through sys.modules.
        sys.modules[module.__name__] = module
        exec(compile(store.read(ref), module.__file__, "exec"), module.__dict__)
        return module

    def import_local(module_name, globals=None, locals=None, fromlist=(), level=0):
        if level == 0:
            return builtins.__import__(module_name, globals, locals, fromlist, level)
        if level != 1:
            raise ImportError("Component relative imports must refer to declared local modules")
        names = (module_name,) if module_name else fromlist
        for item in names:
            if item not in sources:
                raise ImportError(f"Missing pinned Python module {item!r}")
            load(item, sources[item])
        return modules[module_name] if module_name else package

    # Use a per-invocation package for Python's module-aware stdlib (including dataclasses).
    # Keep module lookups independent when two workspaces run the same source concurrently.
    try:
        sys.modules[package_name] = package
        with redirect_stdout(sys.stderr):
            entry = load("__entry__", source_ref)
            function = getattr(entry, name)
            if action_key is not None:
                params = signature(function).parameters
                if "action_key" in params or any(
                    p.kind == Parameter.VAR_KEYWORD for p in params.values()
                ):
                    return function(inputs, parameters, action_key=action_key)
            return function(inputs, parameters)
    finally:
        for module in modules.values():
            sys.modules.pop(module.__name__, None)
        sys.modules.pop(package_name, None)


def checker_entry(store, ref):
    """Resolve a checker descriptor or a self-contained check() source."""
    raw = store.read(ref)
    if raw.lstrip().startswith(b"{"):
        try:
            definition = json.loads(raw)
        except ValueError:
            definition = None
        if isinstance(definition, dict) and definition.get("kind") == "python_checker":
            source = definition.get("source_ref")
            function = definition.get("function")
            evidence = definition.get("evidence_kind")
            if (
                not isinstance(function, str)
                or not function.isidentifier()
                or evidence not in ("test", "simulation", "formal", "empirical", "human")
            ):
                raise Problem("invalid_request", "Invalid checker function or evidence kind")
            binding = {
                "type": "python",
                "function": function,
                "modules": definition.get("modules", {}),
                "dependencies": definition.get("dependencies", {}),
                "packages": definition.get("packages", {}),
            }
            validate_sources(store, {"executor_digest": source, "binding": binding})
            return source, function, evidence, binding
    return ref, "check", "test", {}
