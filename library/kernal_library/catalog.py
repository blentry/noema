"""Read the frozen, offline JSON-LD releases and their content-addressed files."""

from hashlib import sha256
from importlib.resources import files
import json


def documents():
    """Yield (named graph IRI, JSON-LD 1.1 bytes) for each distributed revision."""
    directory = files(__package__).joinpath("knowledge")
    for path in sorted(directory.iterdir(), key=lambda entry: entry.name):
        if path.name.endswith(".jsonld"):
            raw = path.read_bytes()
            yield json.loads(raw)["@id"], raw


def blobs():
    """Yield (blob IRI, original bytes), checking each resource against its release pin."""
    root = files(__package__)
    manifest = root.joinpath("knowledge", "resources-1.0.1.jsonld")
    for entry in json.loads(manifest.read_bytes())["@graph"]:
        if entry["@type"] != "Blob":
            continue
        path = entry["resourcePath"]
        raw = root.joinpath(*path.split("/")).read_bytes()
        digest = sha256(raw).hexdigest()
        iri = "urn:noema:blob:sha256:" + digest
        if entry["sha256"] != digest or entry["@id"] != iri:
            raise ValueError(f"Published file digest mismatch for {path}")
        yield iri, raw
