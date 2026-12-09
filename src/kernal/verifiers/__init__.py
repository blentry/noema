"""Optional assessment rules. A case selects an installed rule by IRI, version and SHA-256."""

from hashlib import sha256
from importlib import import_module
from importlib.resources import files

from pyoxigraph import Literal, NamedNode


_MODULES = {
    "urn:noema:verifier:integer-affine": ("affine", "1"),
    "urn:noema:verifier:finite-population": ("sampling", "1"),
    "urn:noema:verifier:measurement": ("measurement", "1"),
}


def descriptor(verifier):
    """Return the RDF pin values a case author must declare to select this verifier."""
    identifier = verifier.value if isinstance(verifier, NamedNode) else verifier
    if identifier not in _MODULES:
        raise ValueError(f"Unknown assessment verifier {identifier}")
    module, version = _MODULES[identifier]
    raw = files(__package__).joinpath(module + ".py").read_bytes()
    return {"verifier": identifier, "version": version, "digest": "sha256:" + sha256(raw).hexdigest()}


def selected(facts, case):
    node = facts.one(case, "verifier", True)
    version = facts.one(case, "verifierVersion", True)
    digest = facts.one(case, "verifierDigest", True)
    if node is None and version is None and digest is None:
        return None
    if not isinstance(node, NamedNode):
        raise ValueError("Expected a verifier IRI")
    pin = descriptor(node)
    if version != Literal(pin["version"]) or digest != Literal(pin["digest"]):
        raise ValueError("The declared verifier version or source digest differs from the installed rule")
    return pin


def verify(pin, case, outputs, load):
    module, _ = _MODULES[pin["verifier"]]
    return import_module(f".{module}", __package__).verify(case, outputs, load)
