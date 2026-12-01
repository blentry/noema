"""Resolve a port in its author's vocabulary and check it in one plan's scope."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from fractions import Fraction
import json
from importlib.resources import files
import re

from .store import Problem


_active = ContextVar("noema_semantic_scope", default=None)
FACETS = {
    "type": "artifact_type",
    "property_ref": "property",
    "quantity_kind": "quantity_kind",
    "frame_ref": "frame",
    "positive_direction": "direction",
    "environment_ref": "environment",
    "protocol_ref": "protocol",
    "geometry_ref": "geometry",
    "tolerance_ref": "tolerance",
}


class Scope:
    def __init__(self, store, snapshot, extras):
        from .vocabulary import Context

        self.store = store
        self.snapshot = snapshot
        self.extras = tuple(sorted(set(extras)))
        self.context = Context(store, snapshot, self.extras)
        self.authors = {}
        self.ports = {}

    def author(self, refs):
        from .vocabulary import Context

        if refs is None:
            return self.context
        key = tuple(sorted(set(refs)))
        if key not in self.authors:
            self.authors[key] = Context(self.store, None, key)
        return self.authors[key]

    def attach(self, port, author):
        # Keep the object alive. Identical-looking ports in a single plan may use
        # different revisions of their vocabulary.
        self.ports[id(port)] = (port, author)

    def owner(self, port):
        item = self.ports.get(id(port))
        return item[1] if item else self.context


@contextmanager
def use(store, snapshot, extras=()):
    scope = Scope(store, snapshot, extras)
    token = _active.set(scope)
    try:
        yield scope
    finally:
        _active.reset(token)


def current():
    return _active.get()


def rules_ref(store):
    """Pin the code and schemas that decide semantic term and edge behavior."""
    sources = {}
    for name in (
        "semantics.py",
        "vocabulary.py",
        "planner.py",
        "composition.py",
        "schemas/port.schema.json",
        "schemas/term.schema.json",
        "schemas/vocabulary.schema.json",
        "schemas/mapping.schema.json",
    ):
        sources[name] = store.blob(files("kernal").joinpath(name).read_bytes())
    return store.put({"kind": "semantic_rules", "sources": sources})


def _subject_id(subject):
    for key, kind in (("type", "subject_type"), ("resource", "resource")):
        if key in subject:
            yield subject[key], kind


def pin_ports(ports, refs=None, *, material=False, project_local=False):
    """Check every declared reference; return precisely the defining packages used."""
    scope = current()
    if scope is None:
        raise ValueError("A fixed vocabulary scope is required")
    owner = scope.author(refs if refs else None)
    pins = set()
    for port in ports:
        local = project_local and ":" not in port["type"]
        for facet in (port, *port.get("fields", {}).values()):
            scope.attach(facet, owner)
            ids = [(facet[k], kind) for k, kind in FACETS.items() if k in facet]
            if local and facet is port:
                ids = [(identifier, kind) for identifier, kind in ids if kind != "artifact_type"]
            subject = facet.get("subject", {})
            if material and "bind" in subject:
                raise Problem("interface_mismatch", "A material must identify its actual subject")
            ids.extend(_subject_id(subject))
            if "unit" in facet:
                unit = owner.unit(facet["unit"])
                ids.append((unit["id"], "unit"))
                allowed = set(unit.get("quantity_kinds", []))
                quantity = facet.get("quantity_kind")
                quantity_is_unit_specialization = any(
                    mapping["source"] == quantity
                    and mapping["target"] in allowed
                    and mapping["relation"] == "refines"
                    and not mapping.get("requires")
                    for _, mapping in owner.mappings
                )
                if (
                    quantity
                    and allowed
                    and quantity not in allowed
                    and not quantity_is_unit_specialization
                ):
                    raise Problem(
                        "interface_mismatch", f"{facet['unit']} does not measure {quantity}"
                    )
            for identifier, kind in ids:
                owner.term(identifier, kind)
                pins.update(owner.refs_for(identifier))
        encoding = port.get("encoding", "json") if local else owner.encoding(port["type"])
        if encoding != port.get("encoding", encoding):
            raise Problem("interface_mismatch", f"{port['name']}: encoding differs from its type")
        if port.get("fields") and encoding != "json":
            raise Problem(
                "interface_mismatch", f"{port['name']}: JSON fields require JSON encoding"
            )
    return sorted(set(refs or []) | pins)


def component_ports(component):
    return [p for values in component["interface"].values() for p in values]


def type_accepts(source_id, target_id):
    scope = current()
    return source_id == target_id or bool(
        scope and scope.context.relation(source_id, target_id, "artifact_type")
    )


def _relation(source, target, key, kind, facts):
    a, b = source.get(key), target[key]
    if a is None:
        return False
    scope = current()
    if not scope:
        return a == b
    left, right = scope.owner(source), scope.owner(target)
    if a == b:
        return left.meaning(a) == right.meaning(b)
    if left.meaning(a) != scope.context.meaning(a) or right.meaning(b) != scope.context.meaning(b):
        return False
    if kind == "artifact_type":
        if left.encoding(a) != right.encoding(b):
            return False
    return scope.context.relation(a, b, kind, facts=facts)


def _subject_mismatch(source, target):
    subject = target.get("subject")
    if not subject:
        return None
    offered = source.get("subject", {})
    if not offered:
        return "subject: no object supplied"
    for k in ("instance", "resource"):
        if k in subject and subject[k] != offered.get(k):
            return f"subject.{k} requires {subject[k]}, supplied {offered.get(k)}"
    scope = current()
    if "type" in subject:
        provided_type = offered.get("type")
        if provided_type is None:
            return "subject.type: no object type supplied"
        if provided_type != subject["type"] and not (
            scope and scope.context.relation(provided_type, subject["type"], "subject_type")
        ):
            return f"subject.type requires {subject['type']}, supplied {provided_type}"
    if "bind" in subject and not any(k in offered for k in ("instance", "resource", "bind")):
        return "subject: a class alone does not identify the object"
    return None


def bind_subjects(pairs, bindings):
    """Unify concrete objects only inside the current invocation."""
    for source, target in pairs:
        left, right = source.get("subject", {}), target.get("subject", {})
        if "bind" not in right or not ("instance" in left or "resource" in left):
            continue
        name = right["bind"]
        if bindings.setdefault(name, left) != left:
            raise Problem("interface_mismatch", f"Inputs bind {name} to different objects")


def bound_port(port, bindings):
    subject = port.get("subject", {})
    if "bind" in subject:
        if subject["bind"] not in bindings:
            raise Problem("interface_mismatch", f"Output subject {subject['bind']} is unbound")
        return dict(port, subject=bindings[subject["bind"]])
    return port


def facet_mismatch(source, target, *, facts=()):
    scope = current()
    if "encoding" in target:
        supplied = source.get("encoding")
        if supplied is None and scope and ":" in source.get("type", ""):
            supplied = scope.owner(source).encoding(source["type"])
        if target["encoding"] != (supplied or "json"):
            return "artifact encoding differs"
    for key, kind in FACETS.items():
        if key in target and not _relation(source, target, key, kind, facts):
            return f"{key} requires {target[key]!r}, supplied {source.get(key)!r}"
    mismatch = _subject_mismatch(source, target)
    if mismatch:
        return mismatch
    for key in ("unit", "role", "value"):
        if key not in target:
            continue
        if key == "unit" and key in source and scope:
            source_unit = scope.owner(source).unit(source[key])
            target_unit = scope.owner(target).unit(target[key])
            matches = source_unit["id"] == target_unit["id"]
        else:
            matches = source.get(key) == target[key]
        if not matches:
            return f"{key} requires {target[key]!r}, supplied {source.get(key)!r}"
    if source.get("resource", "information") != target.get("resource", "information"):
        return "resource usage differs"
    if "sampling_period_s" in target:
        period = source.get("sampling_period_s")
        if period is None or Fraction(period) != Fraction(target["sampling_period_s"]):
            return f"sampling_period_s requires {target['sampling_period_s']}, supplied {period}"
    allowed = target.get("tolerated_input", target.get("possible_output"))
    if allowed:
        supplied = source.get("possible_output", source.get("tolerated_input"))
        if not supplied:
            return "required interval has no supplied bounds"
        if not (
            Fraction(allowed["min"])
            <= Fraction(supplied["min"])
            <= Fraction(supplied["max"])
            <= Fraction(allowed["max"])
        ):
            return f"range {supplied} exceeds {allowed}"
    for pointer, required in target.get("fields", {}).items():
        provided = source.get("fields", {}).get(pointer)
        if provided is None:
            return f"fields {pointer}: missing declaration"
        mismatch = facet_mismatch(provided, required, facts=facts)
        if mismatch:
            return f"fields {pointer}: {mismatch}"
    return None


def connection_witness(source, target, *, facts=()):
    scope = current()
    relations = {}
    if scope:
        for key, kind in FACETS.items():
            if key in target and key in source:
                relations[key] = {
                    "source_meaning": scope.owner(source).meaning(source[key]),
                    "target_meaning": scope.owner(target).meaning(target[key]),
                    "path": scope.context.witness(source[key], target[key], kind, facts=facts)
                    if source[key] != target[key]
                    else [],
                }
    return {"producer": source, "consumer": target, "relations": relations}


def _pointer(value, pointer):
    for part in pointer.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise ValueError(f"Invalid array index {key}")
            key = int(key)
        value = value[key]
    return value


def validate_bytes(raw, port, encoding):
    if encoding == "bytes":
        if port.get("fields") or port.get("possible_output") or port.get("tolerated_input"):
            raise Problem("interface_mismatch", f"{port['name']}: numeric and field contracts need JSON")
        return
    try:
        value = json.loads(raw, parse_float=Decimal, parse_constant=_invalid_number)
        for pointer, facet in port.get("fields", {}).items():
            field = _pointer(value, pointer)
            typ = facet.get("value")
            classes = {
                "number": (int, Decimal),
                "integer": (int,),
                "boolean": (bool,),
                "string": (str,),
                "object": (dict,),
                "array": (list,),
            }
            if typ and type(field) not in classes[typ]:
                raise ValueError(f"{pointer} requires {typ}")
            _check_range(field, facet, pointer)
        _check_range(value, port, port["name"])
    except (ValueError, UnicodeError, IndexError, KeyError, TypeError) as error:
        raise Problem("interface_mismatch", f"{port['name']}: {error}") from error


def _invalid_number(value):
    raise ValueError(f"Non-finite JSON value {value}")


def _check_range(value, facet, path):
    bounds = facet.get("possible_output", facet.get("tolerated_input"))
    if bounds and not Fraction(bounds["min"]) <= Fraction(str(value)) <= Fraction(bounds["max"]):
        raise ValueError(f"{path} falls outside declared interval")


def decode(raw, port, refs=None):
    """Decode exactly the representation declared by the artifact type."""

    scope = current()
    if scope is None:
        raise ValueError("A fixed vocabulary scope is required")
    owner = scope.author(refs) if refs is not None else scope.owner(port)
    encoding = owner.encoding(port["type"])
    validate_bytes(raw, port, encoding)
    if encoding == "bytes":
        return raw
    return json.loads(raw, parse_constant=lambda c: _invalid_number(c))
