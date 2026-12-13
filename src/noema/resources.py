"""Object/state bindings and physical use recorded in execution checkpoints."""

from collections import defaultdict
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock

from pyoxigraph import Literal, NamedNode, Quad, Store

from .knowledge import n
from .project import project_workspace
from .rdf import NOEMA, RDF_TYPE


_workspace = ContextVar("resource_workspace", default=None)
_lock = RLock()


@contextmanager
def workspace(root, project_id):
    """The application holds the workspace lock for the lifetime of this context."""
    token = _workspace.set((Path(root), project_id))
    try:
        yield
    finally:
        _workspace.reset(token)


def _id(kind, parts):
    encoded = json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()
    return NOEMA + kind + "/" + sha256(encoded).hexdigest()


def _state(material, state):
    if state is None:
        return _id("initialState", material)
    if not isinstance(state, NamedNode):
        raise ValueError(f"Physical state must be an IRI on {material}")
    return state.value


def identity(port, concept, origin, target=None):
    """A receiver selects a use, not a new identity for the supplied object."""
    source = port.facets[""] if port else {}
    receiver = target.facets[""] if target else {}
    role = receiver.get("resource", source.get("resource"))
    state = source.get("resourceState")
    mode = role.value if role else ("exclusive" if state else "information")
    if mode == "information":
        return mode, None
    subject = source.get("subjectInstance", source.get("subjectResource"))
    if subject is not None and not isinstance(subject, NamedNode):
        raise ValueError(f"Physical object must be an IRI on {port.node}")
    # Unnamed supplies retain one identity through subtyping and port aliases.
    material = subject.value if subject else _id("material", [origin, concept.value])
    return mode, (material, _state(material, state))


def guard(dataset, plan):
    """Serialize physical check-and-commit across distinct in-process execution IDs."""
    physical_plan = next(dataset.quads_for_pattern(None, n("material"), None, plan), None)
    return _lock if physical_plan else nullcontext()


def _stores(dataset):
    yield dataset
    if location := _workspace.get():
        root, project_id = location
        current = project_workspace(root, project_id)
        for path in sorted(root.glob("projects/*/dataset")):
            if path.parent != current:
                yield Store.read_only(str(path))


@dataclass
class _Object:
    known: set = field(default_factory=set)
    ended: set = field(default_factory=set)
    occupied: bool = False


def _history(dataset, simulation, execution=None):
    """States are never reissued, so histories merge without a global wall clock."""
    objects = defaultdict(_Object)
    if simulation and execution is None:
        return objects
    for db in (dataset,) if simulation else _stores(dataset):
        for quad in db.quads_for_pattern(None, n("resourceUse"), None, execution):
            root, event = quad.graph_name, quad.object
            if quad.subject != root or Quad(root, RDF_TYPE, n("WorkflowRun"), root) not in db:
                continue
            if (Quad(event, n("simulation"), Literal(True), root) in db) != simulation:
                continue

            def values(subject, prop):
                return [q.object for q in db.quads_for_pattern(subject, n(prop), None, root)]

            released = values(event, "releasedBy")
            for use in values(event, "reservation"):
                (subject,) = values(use, "material")
                obj = objects[subject.value]
                if not released:
                    obj.occupied = True
                obj.ended.update(s.value for s in values(use, "consumedState"))
                obj.known.update(s.value for s in values(use, "establishedState"))
    return objects


def _conflict(reason, record):
    return {
        "reason": reason,
        "material": record["material"],
        "resource_state": record["resource_state"],
    }


def _advance(objects, inputs, outputs):
    """Validate one simultaneous use; preview its effects only in the local projection."""
    incoming, outgoing = {}, {}
    for records, index in ((inputs, incoming), (outputs, outgoing)):
        for record in records:
            if "material" not in record:
                continue
            material, state = record["material"], record["resource_state"]
            obj = objects[material]
            if obj.occupied:
                return _conflict("resource_occupied", record)
            if material in index:
                return _conflict("resource_alias", record)
            if state in obj.ended:
                return _conflict("resource_consumed", record)
            if index is incoming:
                if (obj.known or obj.ended) and state not in obj.known:
                    return _conflict("resource_state_conflict", record)
            elif material not in incoming:
                if obj.known or obj.ended:
                    return _conflict("resource_state_conflict", record)
            elif incoming[material]["resource"] == "consumable" and (
                incoming[material]["resource_state"] == state
            ):
                return _conflict("resource_consumed", record)
            index[material] = record
    for material, record in incoming.items():
        state = record["resource_state"]
        if record["resource"] == "consumable" or (
            material in outgoing and outgoing[material]["resource_state"] != state
        ):
            objects[material].ended.add(state)
        else:
            objects[material].known.add(state)
    for material, record in outgoing.items():
        objects[material].known.add(record["resource_state"])


def check(dataset, steps, simulation=False, deliveries=()):
    """Check all planned transitions and the final handover without reserving anything."""
    uses = [use for step in steps if (use := step.get("resources")) and any(use.values())]
    results = [record for record in deliveries if "material" in record]
    if not uses and not results:
        return None
    objects = _history(dataset, simulation)
    for use in uses:
        if conflict := _advance(objects, use["input"].values(), use["output"].values()):
            return conflict
    return _advance(objects, results, ())


def _simulation(program):
    return program.one(program.header, "simulation", False, graph=program.header) == Literal(True)


def _bindings(program, node, direction):
    graph = program.header
    for binding in sorted(program.values(node, n(direction), graph), key=str):
        material = program.one(binding, "material", False, graph=graph)
        if material is None:
            continue
        state = program.one(binding, "resourceState", False, graph=graph)
        role = program.one(binding, "resource", graph=graph)
        if role.value not in {"exclusive", "consumable"}:
            raise ValueError(f"Invalid physical binding {binding}")
        yield {
            "material": material.value,
            "resource_state": _state(material.value, state),
            "resource": role.value,
            "binding": binding,
        }


def physical(program, state):
    """Real physical operations use the durable intent/receipt protocol."""
    return not _simulation(program) and any(
        next(_bindings(program, NamedNode(state), direction), None)
        for direction in ("input", "output")
    )


def _verify(j, program, event, inputs, outputs):
    simulation = _simulation(program)
    objects = _history(j.db, simulation, j.root if simulation else None)
    conflict = _advance(objects, inputs, outputs)
    if conflict:
        j.add(j.root, "resourceConflict", Literal(conflict["reason"]))
        j.add(event, "material", NamedNode(conflict["material"]))
        j.add(event, "resourceState", NamedNode(conflict["resource_state"]))
        return False
    return True


def acquire(j, program, state, event):
    """Reserve all objects or none in the checkpoint entering this invocation."""
    inputs = list(_bindings(program, NamedNode(state), "input"))
    outputs = list(_bindings(program, NamedNode(state), "output"))
    if not inputs and not outputs:
        return True
    if not _verify(j, program, event, inputs, outputs):
        return False
    j.add(j.root, "resourceUse", event)
    if _simulation(program):
        j.add(event, "simulation", Literal(True))
    for records, prop in ((inputs, "resourceState"), (outputs, "nextResourceState")):
        for record in records:
            material = NamedNode(record["material"])
            use = NamedNode(_id("reservation", [event.value, material.value]))
            j.add(event, "reservation", use)
            j.add(use, "material", material)
            j.add(use, "binding", record["binding"])
            j.add(use, prop, NamedNode(record["resource_state"]))
            if prop == "resourceState":
                j.add(use, "resource", Literal(record["resource"]))
    return True


def _open(j):
    for event in j.values(j.root, "resourceUse"):
        if not j.values(event, "releasedBy"):
            yield event


def intent(j, event):
    """Link the pending action and its reservations before any physical effect."""
    for use in _open(j):
        if not j.values(use, "simulation"):
            j.add(event, "physicalUse", use)


def _release(j, event, by, success):
    j.add(event, "releasedBy", by)
    if not success and not next(
        j.db.quads_for_pattern(None, n("physicalUse"), event, j.root), None
    ):
        return  # Failed before dispatch: only the reservation was real.
    for use in j.values(event, "reservation"):
        before = j.one(use, "resourceState", False)
        after = j.one(use, "nextResourceState", False)
        if before and not after and j.one(use, "resource") == Literal("exclusive"):
            after = before
        if before and before != after:
            j.add(use, "consumedState", before)
        if after and (success or before == after):
            j.add(use, "establishedState", after)


def release(j, state, event):
    """A checked return establishes the new state, regardless of later route failure."""
    for use in _open(j):
        if j.one(use, "state") == NamedNode(state):
            _release(j, use, event, True)


def close(j, status):
    """End a rejected invocation; never turn a planned output into an observation."""
    if status == "rejected":
        for use in _open(j):
            _release(j, use, j.root, False)


def deliver(j, program, event):
    """Even a zero-call plan must still refer to live objects at handover."""
    inputs = list(_bindings(program, program.header, "resultBinding"))
    return not inputs or _verify(j, program, event, inputs, ())
