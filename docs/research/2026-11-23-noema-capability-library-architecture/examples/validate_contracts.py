# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema==4.23.0", "rfc8785==0.1.4"]
# ///
"""Validate JSON schemas, examples, content-addressed derivations, and publication evidence."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin

import rfc8785
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
PUBLISHABLE_KINDS = {"capability", "content", "adapter"}
ENTRY_SCHEMA_IDS = {
    "entry": "https://noema.local/schemas/noema.entry/2",
    "template": "https://noema.local/schemas/noema.template/1",
    "derivation": "https://noema.local/schemas/noema.derivation/1",
    "package": "https://noema.local/schemas/noema.package/1",
}
EXAMPLE_DIRS = {
    "assurance": "assurance",
    "candidate": "candidate",
    "entry": "entry",
    "goal": "goal",
    "goal_template": "goal_template",
    "method": "method",
    "package": "package",
    "port": "port",
    "template": "template",
    "protocol": "protocol",
}
ATTESTATIONS = ROOT / "examples" / "template" / "attestations"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def canonical_json(value) -> bytes:
    return rfc8785.dumps(value)


def sha256_ref(contents: bytes) -> str:
    return "sha256:" + hashlib.sha256(contents).hexdigest()


def derivation_ref(value) -> str:
    return sha256_ref(
        canonical_json({key: item for key, item in value.items() if key != "id"})
    )


def walk_refs(value):
    if isinstance(value, list):
        for item in value:
            yield from walk_refs(item)
    elif isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for item in value.values():
            yield from walk_refs(item)


def load_schemas():
    schemas = {}
    schema_names = {}
    base = "https://noema.local/schemas/"
    for path in sorted((ROOT / "schemas").glob("*.schema.json")):
        schema = read_json(path)
        Draft202012Validator.check_schema(schema)
        name = path.name.removesuffix(".schema.json")
        if (
            name == "entry"
            and set(schema["properties"]["kind"]["enum"]) != PUBLISHABLE_KINDS
        ):
            raise ValueError("Library entries must permit exactly three kinds.")
        identifier = urljoin(base + path.name, schema["$id"])
        if name in ENTRY_SCHEMA_IDS and identifier != ENTRY_SCHEMA_IDS[name]:
            raise ValueError(f"Unexpected contract version for {name}: {identifier}")
        if identifier in schemas:
            raise ValueError(f"Duplicate schema ID at {path}")
        # Relative IDs in the supplied schemas resolve against their retrieval URI.
        schemas[identifier] = {**schema, "$id": identifier}
        schema_names[name] = identifier

    # Resolve references against the frozen local schema set.
    for schema_id, schema in schemas.items():
        for reference in walk_refs(schema):
            base, fragment = urldefrag(urljoin(schema_id, reference))
            if base not in schemas:
                raise ValueError(
                    f"Unresolved schema reference {reference!r} from {schema_id}"
                )
            target = schemas[base]
            if fragment:
                for token in unquote(fragment).removeprefix("/").split("/"):
                    target = target[token.replace("~1", "/").replace("~0", "~")]

    registry = Registry().with_resources(
        (
            (schema_id, Resource.from_contents(schema))
            for schema_id, schema in schemas.items()
        )
    )
    validators = {
        name: Draft202012Validator(schemas[identifier], registry=registry)
        for name, identifier in schema_names.items()
    }
    validators["goal_template"] = Draft202012Validator(
        {"$ref": "https://noema.local/schemas/goal.schema.json#/$defs/goalTemplate"},
        registry=registry,
    )
    return schemas, registry, validators


def check_derivations(validator):
    checked = {}
    counts = 0
    for path in sorted((ROOT / "examples" / "derivation").glob("*.json")):
        value = read_json(path)
        schema_expected_valid = (
            path.name.endswith(".derivation.json")
            or path.name == "id-mismatch.invalid.json"
        )
        errors = list(validator.iter_errors(value))
        if (not errors) != schema_expected_valid:
            detail = errors[0].message if errors else "unexpectedly valid"
            raise ValueError(f"{path.name}: {detail}")
        digest_matches = value["id"] == derivation_ref(value)
        if path.name == "id-mismatch.invalid.json":
            if errors or digest_matches:
                raise ValueError(
                    "Hash-negative fixture must be schema-valid and have a different digest."
                )
        elif schema_expected_valid:
            if not digest_matches:
                raise ValueError(
                    f"{path.name}: derivation id is not the SHA-256 of canonical content without id"
                )
            if value["status"] == "checked":
                checked[value["id"]] = value
        counts += 1
    return checked, counts


def content_objects():
    objects = {}
    for path in sorted(ATTESTATIONS.iterdir()):
        if path.is_file():
            objects[sha256_ref(path.read_bytes())] = path
    return objects


def verify_author_attestation(template, objects):
    signature_ref = template["provenance"]["author_signature_ref"]
    if signature_ref not in objects:
        raise ValueError(
            "Published template author-signature reference does not resolve to a local fixture."
        )
    record_path = objects[signature_ref]
    record = read_json(record_path)
    subject = {"id": template["id"], "version": template["version"]}
    if (
        record.get("schema") != "noema.author_signature/1"
        or record.get("subject") != subject
    ):
        raise ValueError("Author-signature fixture is unrelated to this template.")
    if record.get("author") != template["provenance"]["authored_by"]:
        raise ValueError("Author-signature fixture identifies a different author.")
    payload_ref, public_key_ref, signature_blob_ref = (
        record.get("signed_payload_ref"),
        record.get("public_key_ref"),
        record.get("signature_ref"),
    )
    if not all(
        item in objects for item in (payload_ref, public_key_ref, signature_blob_ref)
    ):
        raise ValueError(
            "Author-signature fixture has an unresolved payload, key, or signature blob."
        )
    payload = json.loads(objects[payload_ref].read_text(encoding="utf-8"))
    unsigned = json.loads(json.dumps(template))
    unsigned["provenance"].pop("author_signature_ref", None)
    if payload != unsigned:
        raise ValueError("Signed payload is not the canonical template body.")
    openssl = shutil.which("openssl")
    if not openssl:
        raise ValueError(
            "OpenSSL is required to verify the published-template signature fixture."
        )
    result = subprocess.run(
        [
            openssl,
            "pkeyutl",
            "-verify",
            "-pubin",
            "-inkey",
            str(objects[public_key_ref]),
            "-rawin",
            "-in",
            str(objects[payload_ref]),
            "-sigfile",
            str(objects[signature_blob_ref]),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(
            f"Template author signature did not verify: {result.stderr.strip()}"
        )


def verify_side_condition_proofs(template, objects, derivations):
    if not template.get("side_condition_proof_refs"):
        return
    discharged = set()
    for proof_ref in template["side_condition_proof_refs"]:
        if proof_ref not in objects:
            raise ValueError(
                "Template side-condition proof reference does not resolve."
            )
        proof = read_json(objects[proof_ref])
        if proof.get("schema") != "noema.side_condition_proof/1":
            raise ValueError(
                "Side-condition proof reference does not identify a proof fixture."
            )
        if proof.get("subject") != {
            "id": template["id"],
            "version": template["version"],
        }:
            raise ValueError(
                "Side-condition proof is unrelated to the published template."
            )
        source_ref = proof.get("source_derivation")
        if source_ref not in derivations or source_ref not in template["derived_from"]:
            raise ValueError(
                "Side-condition proof does not cite a checked source derivation."
            )
        if proof.get("side_condition") not in template["side_conditions"]:
            raise ValueError(
                "Side-condition proof does not discharge a declared condition."
            )
        if proof.get("verdict") != "pass":
            raise ValueError("Published side-condition proof must pass.")
        if proof["checker"] != proof["side_condition"]["checker"]:
            raise ValueError("Side-condition proof was issued by an unrelated checker.")
        if proof_ref not in template["evidence"]:
            raise ValueError(
                "Side-condition proof must also be listed as template evidence."
            )
        discharged.add(canonical_json(proof["side_condition"]))
    required = {canonical_json(condition) for condition in template["side_conditions"]}
    if not required or discharged != required:
        raise ValueError("Publication proof must cover each declared side condition.")


def verify_published_template(template, derivations, objects):
    if template.get("status") != "published":
        return
    if template.get("derived") is not True:
        raise ValueError("Published template must declare derived=true.")
    if template.get("counterexamples") != []:
        raise ValueError(
            "Published template may not contain unresolved or known counterexamples."
        )
    if not template.get("provenance", {}).get("author_signature_ref"):
        raise ValueError("Published template needs an author-signature reference.")
    instances = template.get("instances", [])
    if not instances:
        raise ValueError("Published template needs at least one instance.")
    if not template.get("side_condition_proof_refs"):
        instance_derivations = {item["derivation"] for item in instances}
        if len(instance_derivations) < 3:
            raise ValueError(
                "Without side-condition proof, template needs three distinct checked instance derivations."
            )
    if any(
        reference not in objects and reference not in derivations
        for reference in template["evidence"]
    ):
        raise ValueError("Publication evidence must resolve in the fixture registry.")
    for source in template["derived_from"]:
        if source not in derivations:
            raise ValueError(
                f"Template source derivation is unresolved or unchecked: {source}"
            )
    for instance in instances:
        derivation_id = instance["derivation"]
        if derivation_id not in derivations:
            raise ValueError("Template instance is unresolved or unchecked.")
        derivation = derivations[derivation_id]
        if derivation["boundary"]["inputs"] != [
            {"name": port["name"], "port": port}
            for port in template["boundary"]["inputs"]
        ] or derivation["boundary"]["outputs"] != [
            {"name": port["name"], "port": port}
            for port in template["boundary"]["outputs"]
        ]:
            raise ValueError(
                "Template source instance does not match the published boundary."
            )
    verify_side_condition_proofs(template, objects, derivations)
    verify_author_attestation(template, objects)


def check_fixture_family(family, directory, validator, derivations, objects):
    paths = sorted((ROOT / "examples" / directory).glob("*.json"))
    if not paths:
        raise ValueError(f"No example files for {family}")
    count = 0
    for path in paths:
        value = json.loads(path.read_text(encoding="utf-8"))
        if family == "template" and path.name == "pcb-layout.template.json":
            expected_valid = True
        elif path.name.endswith(".valid.json"):
            expected_valid = True
        elif path.name.endswith(".invalid.json"):
            expected_valid = False
        else:
            raise ValueError(f"Fixture must use valid/invalid filename suffix: {path}")
        errors = list(validator.iter_errors(value))
        if (not errors) != expected_valid:
            detail = errors[0].message if errors else "unexpectedly valid"
            raise ValueError(f"{path.name}: {detail}")
        if family == "entry" and expected_valid:
            if value["kind"] not in PUBLISHABLE_KINDS:
                raise ValueError(
                    "Entry kind is not one of the three publishable kinds."
                )
            if value["payload"]["kind"] != value["kind"]:
                raise ValueError(
                    "Entry payload discriminator does not match entry kind."
                )
        if family == "template" and expected_valid:
            verify_published_template(value, derivations, objects)
        count += 1
    return count


def main():
    schemas, _, validators = load_schemas()
    derivations, derivation_count = check_derivations(validators["derivation"])
    objects = content_objects()
    counts = {"derivation": derivation_count}
    for family, directory in EXAMPLE_DIRS.items():
        counts[family] = check_fixture_family(
            family, directory, validators[family], derivations, objects
        )
    protocol_validator = validators["protocol"]
    cases = read_json(ROOT / "examples" / "action_cases.json")
    for case in cases:
        actual = protocol_validator.is_valid(case["message"])
        if actual != case["valid"]:
            raise ValueError(
                f"Protocol case {case['name']}: expected {case['valid']}, got {actual}."
            )
    verbs = {"discover", "check", "freeze", "run", "submit", "inspect", "register"}
    successful = {case["message"].get("action") for case in cases if case["valid"]}
    rejected = {case["message"].get("action") for case in cases if not case["valid"]}
    if not verbs <= successful or not verbs <= rejected:
        raise ValueError(
            "Every protocol verb requires at least one accepted and one rejected fixture."
        )
    if not any(
        case["valid"]
        and case["message"].get("error", {}).get("code") == "unknown_action"
        for case in cases
    ):
        raise ValueError("Missing accepted unknown-action error response fixture.")
    counts["action_cases"] = len(cases)
    print(
        f"Validated {len(schemas)} schemas, all local references, {sum(counts.values())} examples and protocol cases."
    )
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
