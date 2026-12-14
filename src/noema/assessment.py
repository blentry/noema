"""Run a pinned RDF case and publish evidence within its verified scope."""

from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from graphlib import TopologicalSorter
from hashlib import sha256
from importlib.resources import files
import json

from pyoxigraph import Dataset, Literal, NamedNode, Quad

from . import claim_proofs, inquiry, knowledge, mappings, material_values, ontology, scope_evidence, selected_call, verifiers, workflow
from .scope_evidence import Facts, iri
from .graph_workspace import KIND, REGISTRY, fingerprint, published
from .governance import unavailable_graphs
from .workflow import BLOB, PROV, TYPE, USED, n

DERIVED = NamedNode(PROV + "wasDerivedFrom")
GENERATED_BY = NamedNode(PROV + "wasGeneratedBy")

# The offline verifier reads this literal with ast.literal_eval, without importing Noema.
_RULE_FILES = (
    "assessment.py",
    "claim_proofs.py",
    "context.py",
    "history.py",
    "stages.py",
    "mappings.py",
    "material_values.py",
    "usage.py",
    "knowledge.py",
    "selected_call.py",
    "verifiers/__init__.py",
    "workflow.py",
    "scope_evidence.py",
    "authoring.py",
    "inquiry.py",
    "datasets/semantic/verifiers.json",
    "verifiers/affine.py",
    "verifiers/checks.py",
    "verifiers/sampling.py",
    "verifiers/measurement.py",
)

# The compiled Check takes flat workflow port bindings. The published Python oracle
# receives its ordinary (outputs, parameters) interface, including binary inputs.
_ORACLE = b"""from . import case_oracle

def check(values, parameters):
    inputs = {k[6:]: v for k, v in values.items() if k.startswith("input/")}
    outputs = {k[7:]: v for k, v in values.items() if k.startswith("output/")}
    scope = parameters["scope"]
    args = {**parameters["defaults"], "reference": values["reference"], "inputs": inputs, "scope": scope}
    certificate = parameters.get("certificate")
    if certificate:
        args["certificate"] = certificate
    answer = getattr(case_oracle, parameters["function"])(outputs, args)
    if certificate and (not isinstance(answer, dict) or answer.get("certificate") != certificate):
        raise ValueError("Independent oracle must attest the declared certificate")
    if certificate:
        answer = {k: v for k, v in answer.items() if k != "certificate"}
    if isinstance(answer, dict):
        if set(answer) != {"passed", "scope"} or answer["scope"] != scope:
            raise ValueError("Oracle must attest exactly the declared scope")
        answer = answer["passed"]
    return answer
"""


def _digest(data):
    return "sha256:" + sha256(data).hexdigest()


@cache
def rules_digest():
    return _digest(b"".join(files("noema").joinpath(name).read_bytes() for name in _RULE_FILES))


def _published_ontology_graphs(db):
    return {iri(name) for name in published(db, "ontology")}


def _semantic_scope(db, roots, allowed, extensions, semantic_basis=None):
    names = set(map(iri, ontology.scope(db, roots, extensions)))
    present = {name for name in names if db.contains_named_graph(name)}
    available = _published_ontology_graphs(db) | set(map(iri, extensions))
    available.update(iri(entry["graph"]) for entry in ontology.modules())
    semantic = set(present & (available | set(map(iri, allowed))))
    signals = (
        set(map(iri, extensions))
        | (present & _published_ontology_graphs(db))
        | ({iri(semantic_basis)} if semantic_basis is not None else set())
    )
    for graph in present:
        if next(db.quads_for_pattern(None, ontology.OWL_IMPORTS, None, graph), None) is not None:
            signals.add(graph)
        if graph in allowed and next(
            db.quads_for_pattern(None, TYPE, ontology.OWL_ONTOLOGY, graph), None
        ) is not None:
            signals.add(graph)
    return names, semantic, bool(signals)


def _semantic_basis(db, source_graphs, basis):
    if basis is None:
        return None, None
    from .reasoning import classify

    supplied = iri(basis)
    result = classify(db, sorted(source_graphs))
    if result["result_ref"] != supplied.value:
        return {
            **result,
            "status": "unknown",
            "reason": "semantic_basis_scope_mismatch",
            "provided_basis": supplied.value,
        }, None
    reasoning = iri(result["reasoning_graph"]) if result["status"] == "consistent" else None
    return result, reasoning


def _classify_semantics(db, source_graphs, basis):
    supplied, reasoning = _semantic_basis(db, source_graphs, basis)
    if supplied is not None:
        if supplied["status"] != "consistent":
            return supplied, reasoning
        if reasoning is None or not db.contains_named_graph(reasoning):
            return {"status": "unknown", "reason": "missing_reasoning_graph"}, None
        return supplied, reasoning
    from .reasoning import classify

    result = classify(db, sorted(source_graphs))
    return result, iri(result["reasoning_graph"]) if result["status"] == "consistent" else None


def _closure(db, case, allowed, extensions, semantic_basis=None):
    owners = {
        q.graph_name
        for q in db.quads_for_pattern(case, TYPE, n("QualificationCase"), None)
        if q.graph_name in allowed
    }
    if len(owners) != 1:
        raise ValueError("Select exactly one graph defining the qualification case")
    owner = owners.pop()
    declaration = Facts(db, [owner])
    roots = {
        owner,
        *declaration.values(case, "componentGraph"),
        *declaration.values(case, "implementationGraph"),
        *declaration.values(case, "usesGraph"),
    }
    names, semantic, needs_classification = _semantic_scope(
        db, roots, allowed, extensions, semantic_basis
    )
    base = set(map(iri, ontology.scope(db, ())))
    available = _published_ontology_graphs(db) | set(map(iri, extensions)) | base
    inactive = unavailable_graphs(db)
    pins = set()
    index = ontology.ImportIndex(db, set(map(iri, names)) | allowed | extensions)
    for name in names:
        graph = iri(name)
        if name in inactive:
            raise ValueError(f"Unavailable pinned case dependency {graph}")
        if graph in base - roots - extensions and not db.contains_named_graph(graph):
            # A standalone in-memory Store may contain only application graphs.
            continue
        if not db.contains_named_graph(graph) or graph not in allowed | available:
            raise ValueError(f"Missing pinned case dependency {graph}")
        for quad in db.quads_for_pattern(None, ontology.OWL_IMPORTS, None, graph):
            owners = index.resolve(quad.object)
            if len(owners) != 1:
                # HermiT records unresolved or ambiguous imports as an unknown
                # semantic result. Keep the case inspectable with no execution.
                continue
            if iri(owners[0]) not in names:
                continue
            if iri(owners[0]) not in allowed | available:
                raise ValueError(f"Ontology import is outside the selected scope {owners[0]}")
        pins.add(graph)
    semantic_result = None
    reasoning_graph = None
    if needs_classification:
        semantic_result, reasoning_graph = _classify_semantics(db, semantic, semantic_basis)
        if semantic_result["status"] == "consistent" and reasoning_graph is not None:
            pins.add(reasoning_graph)
    return owner, pins, semantic_result, reasoning_graph


def _read(facts, material, load):
    source = facts.one(material, "source")
    raw = workflow._raw(load, workflow._source(source))
    length = facts.one(material, "byteLength", optional=True)
    if length is not None and int(length.value) != len(raw):
        raise ValueError(f"Wrong byte length on {material}")
    media = facts.one(material, "mediaType").value.split(";")[0]
    if media == "application/json" or media.endswith("+json"):
        return json.loads(raw, parse_float=Decimal)
    return raw


def _interface(case):
    f = case.f
    graphs, types = case.graphs, case.types

    def port(node):
        origins = [facts for facts in graphs.values() if facts.values(node, n("concept"))]
        if len(origins) != 1:
            raise ValueError(f"Ambiguous port definition for {node}")
        return knowledge.read_port(origins[0], node)

    required = case.declaration.indexed(case.component, "inputPort", "portName")
    if required.keys() != case.materials.keys():
        return "Fixed inputs and required ports differ"
    bindings = {}
    for key, req in required.items():
        actual_type, actual = port(f.one(case.materials[key], "port"))
        required_type, target = port(req)
        if types.path(actual_type, required_type) is None:
            return f"{key} requires {required_type}"
        try:
            point = material_values.point_port(actual, target, case.raw[key])
        except (ValueError, IndexError, KeyError, TypeError, ArithmeticError) as exc:
            return f"{key}: {exc}"
        mismatch = knowledge.match_port(point, target, bindings)
        if mismatch:
            return f"{key}: {mismatch}"
    for name, req in f.indexed(case.goal, "outputPort", "portName").items():
        required_type, target = port(req)
        actual_type, source = port(case.outputs[name])
        if types.path(actual_type, required_type) is None:
            return f"{name} requires {required_type}"
        mismatch = knowledge.match_port(knowledge.bound_output(source, bindings), target, bindings)
        if mismatch:
            return f"{name}: {mismatch}"
    return None


@dataclass(frozen=True)
class Outcome:
    kind: str
    stage: str
    code: str
    detail: str = ""
    grade: int | None = None


def _content_identity(raw):
    """JSON formatting and decimal spelling do not make a holdout independent."""

    def identify(value):
        if isinstance(value, Decimal):
            return ("number", material_values.number(value))
        if isinstance(value, dict):
            return ("object", tuple(sorted((k, identify(v)) for k, v in value.items())))
        if isinstance(value, list):
            return ("array", tuple(map(identify, value)))
        return (type(value).__name__, value)

    try:
        return identify(json.loads(raw, parse_float=Decimal, parse_int=Decimal))
    except (UnicodeError, ValueError):
        return ("bytes", _digest(raw))


def _traceback(tb):
    while tb is not None:
        yield tb
        tb = tb.tb_next


class Case:
    def __init__(self, db, case, allowed, load, extensions, semantic_basis=None):
        owner, pins, semantic_result, reasoning_graph = _closure(
            db, case, allowed, extensions, semantic_basis
        )
        f = self.f = Facts(db, pins)
        self.case, self.pins = case, pins
        self.semantic_result = semantic_result
        self.semantic_graph = reasoning_graph
        declaration = Facts(db, [owner])
        self.graphs = {g: knowledge.Facts(db, g) for g in pins}
        self.types = knowledge.Types(self.graphs.values())
        self.component = declaration.one(case, "component")
        graph = declaration.one(case, "componentGraph", True)
        if graph is None:
            owners = [g for g, facts in self.graphs.items()
                      if knowledge.component_membership(facts, self.component, self.types)]
            if len(owners) != 1:
                raise ValueError("Case must select one component revision")
            graph = owners[0]
        call = {"component": self.component.value, "graph": graph.value}
        for prop, key in (("implementation", "implementation"), ("implementationGraph", "implementation_graph")):
            value = declaration.one(case, prop, True)
            if value is not None:
                call[key] = value.value
        self.call = selected_call.resolve(self.graphs, selected_call.call_spec(call), self.types)
        self.component_graph = self.call.graph
        self.declaration = Facts(db, [self.component_graph])
        self.implementation = self.call.implementation or self.component
        self.implementation_graph = self.call.implementation_graph or self.component_graph
        self.version = self.declaration.one(self.component, "version")
        self.implementation_version = Literal(self.call.implementation_version or self.version.value)
        requested_version = declaration.one(case, "implementationVersion", True)
        if requested_version not in (None, self.implementation_version):
            raise ValueError("The case selects a different implementation version")
        self.scope = declaration.one(case, "scope")
        self.scope_version = f.one(self.scope, "version")
        self.scope_kind = scope_evidence.scope_kind(f, self.scope)
        self.certificate = f.one(case, "certificate", True)
        self.checked_certificate = None
        self.goal = f.one(case, "goal")
        if f.one(self.goal, "scope") != self.scope:
            raise ValueError("Qualification goal and case have different scopes")
        self.claims = sorted(f.values(self.goal, "acceptance"), key=str)
        if not self.claims:
            raise ValueError("Missing acceptance claim")
        self.axis = f.one(case, "axis").value
        if not self.axis.strip():
            raise ValueError("A qualification axis is required")
        if (declaration.one(case, "version") != self.version or
                declaration.one(case, "scopeVersion", True) not in (None, self.scope_version)):
            raise ValueError("Component, case and scope versions disagree")
        self.expect = f.one(case, "expectedOutcome").value
        self.rejection = tuple(f.one(case, p, True) for p in ("rejectionStage", "rejectionCode"))
        if not (
            (self.expect == "reject" and all(self.rejection))
            or (self.expect == "pass" and not any(self.rejection))
        ):
            raise ValueError("Invalid expected outcome or rejection diagnostic")
        self.checker, self.oracle = (f.one(case, p) for p in ("checker", "oracle"))
        self.materials = {}
        witness_owner = case if self.scope_kind in verifiers.domains() else self.scope
        for m in f.values(witness_owner, "material"):
            key = f.one(f.one(m, "port"), "portName").value
            if key in self.materials:
                raise ValueError(f"Repeated input port {key}")
            self.materials[key] = m
        self.raw = {k: _read(f, m, load) for k, m in self.materials.items()}
        _read(f, self.oracle, load)
        self.outputs = self.declaration.indexed(self.component, "outputPort", "portName")
        requested = f.indexed(self.goal, "outputPort", "portName")
        if not requested.keys() <= self.outputs.keys():
            raise ValueError("Goal requests an undeclared component output")
        self.kinds = {f.one(c, "evidenceKind").value for c in self.claims}
        grades = [workflow._value(f.one(c, "minGrade")) for c in self.claims]
        if any(type(g) is not int or g < 0 for g in grades):
            raise ValueError("Evidence grades must be nonnegative integers")
        self.min_grade = max(grades)
        self.verifier = None
        self.verifier_error = None
        try:
            self.verifier = verifiers.select(
                declaration, case, f, self.graphs, kind=self.scope_kind,
                predicates={scope_evidence.claim_predicate(f, claim) for claim in self.claims},
                axis=self.axis, kinds=self.kinds,
            )
            if self.verifier and len(self.claims) != 1:
                raise verifiers.MethodError("A method must target a single qualification claim")
        except verifiers.MethodError as exc:
            self.verifier_error = Outcome("unknown", exc.stage, exc.code, str(exc))
        except (TypeError, KeyError, ValueError) as exc:
            self.verifier_error = Outcome("unknown", "verifier", "unverified_verifier", str(exc))
        self.method_basis = set()
        self.method_conditions = []
        self.certificate_basis = {}
        self.comparison = {}
        # Bind executions and judgments to graph contents even in an unpublished in-memory Store.
        self.digests = {g: fingerprint(db.quads_for_pattern(None, None, None, g)) for g in pins}
        self.rules = rules_digest()
        key = json.dumps(
            [
                case.value,
                sorted((g.value, digest) for g, digest in self.digests.items()),
                self.rules,
                self.verifier_error and vars(self.verifier_error),
                self.semantic_result,
            ]
        ).encode()
        self.base = "urn:noema:graph:assessment:" + sha256(key).hexdigest()
        self.plan = iri(self.base + "/plan")
        self.execution = iri(self.base + "/execution")
        self.verify = iri(self.base + "/oracle")
        self.entry = self.call.entry
        self.target = f.one(case, "target")
        self.realization = f.one(case, "realization")
        if self.target.value not in {"realization", "package"}:
            raise ValueError("Unknown qualification target")
        realization = Facts(db, self.call.pins)
        declared = realization.values(self.entry, "realization") | Facts(
            db, [self.implementation_graph]
        ).values(self.implementation, "realization")
        if (
            not declared
            and self.target == Literal("realization")
            and self.realization != self.implementation
        ):
            raise ValueError("Qualification realization needs a declaration on its implementation")
        if declared and declared != {self.realization}:
            raise ValueError("Qualification names a different realization")
        self.sources = {f.one(self.checker, "source")}
        self.sources.update(f.one(m, "source") for m in f.values(self.checker, "module"))
        self.sources.update(
            f.one(m, "source") for m in f.values(self.checker, "resource")
            if f.one(m, "name").value.endswith(".py")
        )

    def compile(self, save, method_inputs=None):
        """Run the component before bringing the oracle into the workflow's data."""
        f, graph = self.f, Dataset()
        plan = self.plan

        def add(s, p, o):
            graph.add(Quad(s, n(p) if isinstance(p, str) else p, o, plan))

        def child(key):
            return iri(self.base + "/" + key)

        def binding(step, direction, local, key, i):
            item = iri(f"{step.value}/{direction}/{i}")
            add(step, direction, item)
            add(item, "portName", Literal(local))
            add(item, "dataKey", Literal(key))

        def data(step, material, key):
            add(step, TYPE, n("Data"))
            add(step, "source", f.one(material, "source"))
            add(step, "mediaType", f.one(material, "mediaType"))
            add(step, "resultKey", Literal(key))

        add(plan, TYPE, n("Plan"))
        for g in self.pins:
            add(plan, "usesGraph", g)
        invoke = child("invoke")
        add(invoke, TYPE, n("Invoke"))
        selected_call.bind_invoke(self.call, invoke, plan, add)
        chain = []
        for i, (name, m) in enumerate(sorted(self.materials.items())):
            step = child(f"input/{i}")
            data(step, m, "input/" + name)
            chain.append(step)
            binding(invoke, "input", name, "input/" + name, i)
        chain.append(invoke)
        projections = {}
        outputs_by_node = {node: name for name, node in self.outputs.items()}
        for i, name in enumerate(sorted(self.outputs)):
            node = self.outputs[name]
            source = self.declaration.one(node, "projectFrom", True)
            if source is None:
                binding(invoke, "output", name, "output/" + name, i)
            elif source in outputs_by_node:
                projections[name] = outputs_by_node[source]
            else:
                raise ValueError("Projection must use a declared output of the same component")
        project = {}
        for i, name in enumerate(TopologicalSorter({k: [v] for k, v in projections.items()}).static_order()):
            if name not in projections:
                continue
            step = child(f"projection/{i}")
            chain.append(step)
            add(step, "portGraph", self.component_graph)
            add(step, "sourcePort", self.outputs[name])
            add(step, "concept", self.declaration.one(self.outputs[name], "concept"))
            pointer = self.declaration.one(self.outputs[name], "pointer").value
            project[step] = "output/" + projections[name], "output/" + name, {"pointer": pointer}
        for required in self.call.checks:
            add(plan, "requiresCheck", required)
        for i, claim in enumerate(self.claims):
            step = child(f"claim/{i}")
            chain.append(step)
            add(step, TYPE, n("Check"))
            add(step, "claim", claim)
            add(step, "assessesInvocation", invoke)
            add(step, "scope", self.scope)
            add(plan, "acceptance", claim)
            add(plan, "requiresCheck", step)
            for j, name in enumerate(sorted(self.outputs)):
                binding(step, "input", name, "output/" + name, j)
        refstep = child("reference")
        data(refstep, self.oracle, "reference")
        check = self.verify
        chain.extend([refstep, check])
        add(plan, "requiresCheck", check)
        add(check, TYPE, n("Check"))
        add(check, "evidence", self.checker)
        add(check, "evidence", self.oracle)
        ref = save(_ORACLE)
        if ref != _digest(_ORACLE):
            raise ValueError("Oracle adapter digest mismatch")
        add(check, "source", iri(BLOB + ref))
        add(check, "function", Literal("check"))
        module = child("oracle-module")
        add(check, "module", module)
        add(module, "name", Literal("case_oracle"))
        add(module, "source", f.one(self.checker, "source"))
        for prop in (
            "module",
            "package",
            "resource",
            "environmentFile",
            "environmentExecutable",
            "executable",
            "requiredDistribution",
            "evidenceKind",
        ):
            for dep in f.values(self.checker, prop):
                add(check, prop, dep)
        defaults = f.one(self.checker, "parameters", True)
        parameters = {
            "scope": self.scope.value,
            "function": f.one(self.checker, "function").value,
            "defaults": workflow._value(defaults) if defaults else {},
        }
        if self.certificate is not None:
            parameters["certificate"] = self.certificate.value
        if (
            not isinstance(parameters["defaults"], dict)
            or not parameters["function"].isidentifier()
        ):
            raise ValueError("Invalid oracle binding")
        add(check, "parameters", Literal(json.dumps(parameters), datatype=workflow.JSON))
        keys = [
            "reference",
            *("input/" + k for k in sorted(self.materials)),
            *("output/" + k for k in sorted(self.outputs)),
        ]
        for i, key in enumerate(keys):
            binding(check, "input", key, key, i)
        if self.verifier:
            method = self.verifier
            call = method.call
            add(plan, "adopt", call.graph)
            if method.adapter:
                request, output, pointer = method_inputs
                payload = workflow._json(request).encode()
                if save(payload) != _digest(payload):
                    raise ValueError("Verifier input digest mismatch")
                request_step = child("method/request")
                chain.append(request_step)
                add(request_step, TYPE, n("Data"))
                add(request_step, "source", iri(BLOB + _digest(payload)))
                add(request_step, "mediaType", Literal("application/json"))
                add(request_step, "resultKey", Literal("method/request"))
                actual = "output/" + output
                if pointer:
                    projection = child("method/projection")
                    chain.append(projection)
                    project[projection] = actual, "method/actual", {"pointer": pointer}
                    actual = "method/actual"
                method_inputs = {"request": "method/request", "actual": actual}
            step = child("method/invoke")
            chain.append(step)
            add(step, TYPE, n("Invoke"))
            add(step, "stepPosition", Literal(1))
            add(plan, "decisionPlan", Literal(json.dumps(method.plan(method_inputs), sort_keys=True)))
            selected_call.bind_invoke(call, step, plan, add)
            for required in call.checks:
                add(plan, "requiresCheck", required)
            for i, (name, key) in enumerate(sorted(method_inputs.items())):
                binding(step, "input", name, key, i)
            output = method.assertion["output"]
            binding(step, "output", output, "method/report", 0)
        chain.append(child("final"))
        add(chain[-1], TYPE, n("Final"))
        add(plan, "entry", chain[0])
        for here, after in zip(chain, chain[1:]):
            if here in project:
                mappings.emit(add, here, after, *project[here])
            else:
                add(here, "next", after)
        if self.f.db.contains_named_graph(plan):
            if Dataset(self.f.db.quads_for_pattern(None, None, None, plan)) != graph:
                raise ValueError("Conflicting immutable assessment plan")
        else:
            self.f.db.extend(graph)

    @staticmethod
    def reachable(program, entry):
        pending, seen = [entry.value], set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            state = program.states[name]
            pending.extend(state.edges.values())
            pending.extend(state.branches)
        return seen

    def source_overlap(self, program, method_states):
        # Keep checker dependencies separate from the producer, also for nested calls.
        sources = set(self.sources)
        for name in method_states:
            state = program.states[name]
            if state.source and state.kind in {"Bound", "Check"}:
                sources.update(iri(BLOB + ref) for ref in (state.source, *state.modules.values()))
                sources.update(iri(BLOB + ref) for name, ref in state.resources.items() if name.endswith(".py"))
        for name in self.reachable(program, self.entry):
            state = program.states[name]
            if state.kind == "Bound" and state.source:
                refs = {state.source, *state.modules.values(), *state.resources.values()}
                refs.update(workflow._blob_references(state.parameters))
                if any(iri(BLOB + r) in sources for r in refs):
                    return True
        return False

    def ancestors(self, materials):
        pending, visited = list(materials), set()
        while pending:
            item = pending.pop()
            if item not in visited:
                visited.add(item)
                pending.extend(self.f.values(item, DERIVED))
                for activity in self.f.values(item, GENERATED_BY):
                    pending.extend(self.f.values(activity, USED))
        return visited

    def lineage(self, materials, load):
        identities, origins = set(), set()
        for item in self.ancestors(materials):
            ref = item if item.value.startswith(BLOB) else self.f.one(item, "source")
            identities.add(_content_identity(workflow._raw(load, workflow._source(ref))))
            origins.update(self.f.values(item, "acquisitionId"))
        return identities, origins

    def check_observation_sources(self):
        """A labelled observation cannot change the mode of its generating activity."""
        observations = self.f.values(self.oracle, "measurement")
        materials = {m for obs in observations for m in self.f.values(obs, "material")}
        for item in self.ancestors(observations | materials):
            for node in {item, *self.f.values(item, GENERATED_BY)}:
                mode = self.f.values(node, "simulation")
                if Literal(True) in mode or Literal("simulation") in self.f.values(node, "evidenceKind"):
                    raise ValueError("Simulated observations cannot establish physical validation")
                if n("WorkflowRun") in self.f.values(node, TYPE) and mode != {Literal(False)}:
                    raise ValueError("A recorded observation requires an identified execution mode")

    def observe(self, load, save):
        if self.semantic_result is not None and self.semantic_result["status"] != "consistent":
            code = "semantic_inconsistent" if self.semantic_result["status"] == "inconsistent" else "semantic_unknown"
            return Outcome("unknown", "semantic", code, self.semantic_result.get("reason", ""))
        if self.verifier_error:
            return self.verifier_error
        for node, graph in ((self.component, self.component_graph),
                            (self.implementation, self.implementation_graph)):
            scopes = self.graphs[graph].values(node, n("scope"))
            if scopes and not any(self.types.path(self.scope, domain) is not None for domain in scopes):
                return Outcome("unknown", "plan", "scope_mismatch", f"Scope is outside {node}")
        mismatch = _interface(self)
        if mismatch:
            return Outcome("reject", "plan", "interface_mismatch", mismatch)
        method_inputs = None
        if self.verifier:
            try:
                method = self.verifier
                if self.axis == "validation":
                    self.check_observation_sources()
                scope_evidence._blob(method.source, load)
                method_inputs = (method.adapter.prepare(self, load) if method.adapter
                                 else method.bindings(self))
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, OSError, SyntaxError) as exc:
                return self.invalid_method(exc)
        self.compile(save, method_inputs)
        program = workflow.Program(self.f.db, self.plan, self.execution)
        method_states = self.reachable(program, self.verifier.call.entry) if self.verifier else set()
        if self.source_overlap(program, method_states):
            return Outcome("unknown", "oracle", "same_source")
        try:
            inputs, origins = self.lineage(self.materials.values(), load)
            reference, ref_origins = self.lineage([self.oracle], load)
        except (ValueError, KeyError, OSError) as exc:
            return Outcome("unknown", "oracle", "incomplete_provenance", str(exc))
        for name, state in program.states.items():
            if state.kind == "Data" and not name.startswith(self.base + "/"):
                inputs.add(_content_identity(workflow._raw(load, state.source)))
        if inputs & reference:
            return Outcome("unknown", "oracle", "shared_reference")
        conditional = ""
        if origins & ref_origins:
            policy = self.f.one(self.case, "independence", True)
            material_parts = [
                self.f.one(m, "partition", True) for m in self.ancestors(self.materials.values())
            ]
            ref_parts = [self.f.one(m, "partition", True) for m in self.ancestors([self.oracle])]
            if (
                policy == Literal("declared_partition")
                and all(material_parts + ref_parts)
                and set(material_parts).isdisjoint(ref_parts)
            ):
                conditional = "Declared partitions of the shared acquisition must be independent"
            else:
                return Outcome("unknown", "oracle", "shared_reference")
        elif ref_origins and any(
            not self.f.values(m, "acquisitionId") for m in self.ancestors(self.materials.values())
        ):
            conditional = "The input acquisition must be independent of the reference acquisition"
        for claim in self.claims:
            checker = self.f.one(claim, "checker")
            kind = self.f.one(checker, "evidenceKind", True)
            axis = self.f.one(claim, "axis", True)
            if axis and axis.value != self.axis:
                return Outcome("unknown", "oracle", "axis_mismatch")
            if kind and kind != self.f.one(claim, "evidenceKind"):
                return Outcome("unknown", "oracle", "evidence_kind_mismatch")
        try:
            result = workflow.run(
                self.f.db, self.plan, self.execution, load_blob=load, save_blob=save
            )
        except Exception as exc:
            # Only an actual target binding may supply a specified negative run outcome.
            journal = workflow.Journal(self.f.db, self.execution)
            active = [t.state for t in journal.tokens().values()] if journal.head else []
            if method_states.intersection(active):
                return self.invalid_method(exc)
            target = len(active) == 1 and program.states[active[0]].kind == "Bound"
            source_failure = any(
                frame.tb_frame.f_globals.get("__name__", "").startswith("_noema_")
                for frame in _traceback(exc.__traceback__)
            )
            if (
                target
                and source_failure
                and isinstance(exc, (ValueError, ArithmeticError))
                and self.expect == "reject"
                and type(exc).__name__ == self.rejection[1].value
            ):
                return Outcome("reject", "run", type(exc).__name__, str(exc))
            return Outcome("unknown", "run" if target else "oracle", type(exc).__name__, str(exc))
        if mismatch := result.get("material_mismatch"):
            if self.verifier and any(self.f.db.quads_for_pattern(
                None, n("state"), iri(self.base + "/method/invoke"), self.execution
            )):
                return self.invalid_method(mismatch)
            return Outcome("reject", "run", "interface_mismatch", mismatch)
        events = self.f.db.quads_for_pattern(None, TYPE, n("CheckEvidence"), self.execution)
        journal = Facts(self.f.db, [self.execution])
        for event in events:
            outcome = journal.one(event.subject, "outcome").value
            if outcome != "pass":
                state = journal.one(event.subject, "state")
                if state.value in method_states:
                    return self.invalid_method("The verification component failed its own checker")
                oracle = state == self.verify
                grade = int(journal.one(event.subject, "grade").value)
                if outcome == "unknown" and 0 < grade < self.min_grade:
                    return Outcome("unknown", "oracle", "insufficient_grade", grade=grade)
                return Outcome(
                    "reject" if outcome == "fail" else "unknown",
                    "oracle" if oracle else "run",
                    ("oracle_mismatch" if oracle else "claim_failed")
                    if outcome == "fail"
                    else "inconclusive",
                )
        if result["status"] != "completed" or result.get("unverified") or result.get("conditions"):
            return Outcome("unknown", "run", result["status"])
        if self.verifier:
            try:
                outcome = self.method_result(result)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                return self.invalid_method(exc)
            if conditional and outcome.kind in {"accept", "conditional"}:
                return Outcome("conditional", "oracle", "independence_premise", conditional)
            return outcome
        if result["accepted"] is not True:
            return Outcome("unknown", "run", result["status"])
        if conditional:
            return Outcome("conditional", "oracle", "independence_premise", conditional)
        return Outcome("accept", "oracle", "pass")

    def invalid_method(self, exc):
        rule = self.verifier.policy
        return Outcome("unknown", rule.get("stage", "verifier"),
                       rule.get("invalid", "unverified_verifier"), str(exc))

    def method_result(self, result):
        method = self.verifier
        report = result["data"]["method/report"]
        decision = inquiry.decision(report, method.assertion.get("pointer", ""))
        (answer,) = result["decisions"]
        (proof,) = answer["evidence"]
        self.method_basis.add(method.source)
        self.method_conditions = proof["conditions"]
        verdict = answer["verdict"]
        if verdict == "conditional" and proof["verdict"] != "pass":
            return self.invalid_method("An unproven condition cannot establish a counterexample")
        if verdict == "pass" and result["accepted"] is not True:
            return self.invalid_method("Missing accepted execution")
        if method.adapter:
            self.comparison.update({key: Literal(v) for key, v in report.get("comparison", {}).items()})
            if self.certificate and verdict in {"pass", "conditional"}:
                self.checked_certificate = {**self.certificate_basis, **report["certificate"]}
        kind = {"pass": "accept", "fail": "reject"}.get(verdict, verdict)
        return Outcome(kind, method.policy.get("stage", "verifier"),
                       str(decision.get("code", verdict)), str(decision.get("detail", "")))


def assess(
    dataset,
    case_iri,
    graph_iris,
    *,
    load_blob,
    save_blob,
    ontology_graphs=(),
    semantic_basis=None,
):
    """Return a JSON-compatible case outcome and atomically publish its RDF evidence graph.

    graph_iris supplies eligible revisions. ontology_graphs adds selected semantic premises.
    Scope, claims and all code
    are selected from the case's pinned graph closure. A matching rejection passes the
    case with positive=False. Only independent, in-scope passes qualify a component.
    """
    c = Case(
        dataset,
        iri(case_iri),
        set(map(iri, graph_iris)),
        load_blob,
        set(map(iri, ontology_graphs)),
        semantic_basis,
    )
    registry = Facts(dataset, [REGISTRY])
    previous = registry.one(iri(c.base), "terminalAssessment", True)
    if previous is not None:
        return _result(dataset, previous)
    observed = c.observe(load_blob, save_blob)
    grade = (
        observed.grade if observed.grade is not None else (0 if observed.kind == "unknown" else 2)
    )
    expected = tuple(x.value if x else None for x in c.rejection)
    if grade and grade < c.min_grade:
        observed = Outcome("unknown", "oracle", "insufficient_grade")
    if observed.kind == "conditional":
        status = "passed" if c.method_conditions and observed.stage != "oracle" else "blocked"
        verdict = "conditional"
    elif observed.kind == "conflict":
        status, verdict = "failed", "conflict"
    elif observed.kind == "unknown":
        status, verdict = "blocked", "unknown"
    elif (
        c.expect == "reject"
        and observed.kind == "reject"
        and (observed.stage, observed.code) != expected
    ):
        status, verdict = "blocked", "unknown"
    elif (c.expect == "pass") == (observed.kind == "accept"):
        status, verdict = "passed", "pass"
    else:
        status, verdict = "failed", "fail"
    positive = verdict == "pass" and c.expect == "pass"
    # A transient blocked observation and a later successful retry have distinct identities.
    suffix = _digest(json.dumps([status, observed.__dict__], sort_keys=True).encode())[7:]
    graph = iri(c.base + "/result/" + suffix)
    judgment = iri(graph.value + "/judgment")
    triples = Dataset()

    def add(s, p, o):
        triples.add(Quad(s, n(p) if isinstance(p, str) else p, o, graph))

    add(graph, TYPE, n("Assessment"))
    add(graph, TYPE, NamedNode(PROV + "Activity"))
    add(graph, "caseJudgment", judgment)
    add(graph, "rulesDigest", Literal(c.rules))
    add(graph, "judgment", judgment)
    add(graph, USED, c.case)
    add(graph, "status", Literal(status))
    for pin in c.pins:
        add(graph, "usesGraph", pin)
        add(pin, "graphDigest", Literal(c.digests[pin]))
    scope = c.scope
    if c.scope_kind in verifiers.domains() and not c.checked_certificate:
        scope = iri(graph.value + "/witness-scope")
        add(scope, TYPE, n("FixedMaterialScope"))
        add(scope, "version", c.scope_version)
        for material in c.materials.values():
            add(scope, "material", material)
        add(judgment, "requestedScope", c.scope)
    context = {
        "component": c.component,
        "componentGraph": c.component_graph,
        "implementation": c.implementation,
        "implementationGraph": c.implementation_graph,
        "implementationVersion": c.implementation_version,
        "scopeVersion": c.scope_version,
        "scope": scope,
        "case": c.case,
        "checker": c.checker,
        "oracle": c.oracle,
        "target": c.target,
        "realization": c.realization,
        "version": c.version,
        "axis": Literal(c.axis),
        "grade": Literal(grade),
        "verdict": Literal(verdict),
        "positive": Literal(positive),
        "stage": Literal(observed.stage),
        "code": Literal(observed.code),
        "expectedOutcome": Literal(c.expect),
    }

    if c.semantic_result is not None:
        context["semanticBasis"] = iri(c.semantic_result["result_ref"])
        context["semanticStatus"] = Literal(c.semantic_result["status"])
        if c.semantic_result.get("reason"):
            context["semanticReason"] = Literal(c.semantic_result["reason"])
        if c.semantic_graph is not None:
            context["reasoningGraph"] = c.semantic_graph

    if c.verifier:
        context.update(c.verifier.pins())
    package = c.f.one(c.case, "package", True)
    if package is not None:
        context["package"] = package

    def record(node):
        add(node, TYPE, n("Judgment"))
        add(node, GENERATED_BY, graph)
        for prop, value in context.items():
            add(node, prop, value)
        for text in c.method_conditions:
            add(node, "condition", Literal(text))

    record(judgment)
    if c.checked_certificate:
        cert = iri(graph.value + "/certificate")
        add(judgment, "certificate", cert)
        add(cert, TYPE, c.f.one(c.certificate, TYPE))
        add(cert, DERIVED, c.certificate)
        add(cert, "claim", c.claims[0])
        add(cert, "scope", scope)
        for text in c.method_conditions:
            add(cert, "condition", Literal(text))
        for key, value in c.checked_certificate.items():
            if isinstance(value, list):
                add(cert, key, Literal(json.dumps(value), datatype=workflow.JSON))
            else:
                add(cert, key, value if isinstance(value, NamedNode) else Literal(value))
    if observed.detail:
        add(
            judgment,
            "condition" if verdict == "conditional" and observed.stage == "oracle" else "reason",
            Literal(observed.detail),
        )
    concrete = {}
    if dataset.contains_named_graph(c.execution):
        add(graph, USED, c.execution)
        add(graph, "execution", c.execution)
        add(
            graph,
            "executionDigest",
            Literal(fingerprint(dataset.quads_for_pattern(None, None, None, c.execution))),
        )
        add(judgment, DERIVED, c.execution)
        journal = Facts(dataset, [c.execution])
        run_judgment = journal.one(c.execution, "judgment", True)
        if run_judgment:
            for item in journal.values(run_judgment, "claimJudgment"):
                instance = journal.one(item, "claimInstance")
                invocation = journal.one(instance, "invocation")
                if journal.values(invocation, "state") == {iri(c.base + "/invoke")}:
                    concrete.setdefault(journal.one(item, "claim"), set()).add(item)
        if c.verifier:
            for q in dataset.quads_for_pattern(None, n("state"), c.verifier.call.entry, c.execution):
                if c.verifier.source in journal.values(q.subject, USED):
                    add(judgment, "evidence", q.subject)
                    add(graph, USED, c.verifier.source)
        for q in dataset.quads_for_pattern(None, TYPE, n("CheckEvidence"), c.execution):
            add(judgment, "evidence", q.subject)
            if journal.one(q.subject, "state") == c.verify:
                for source in c.sources:
                    add(graph, USED, source)
    # An unsuccessful conjunction does not refute every claim. Record each
    # untested obligation too, without granting an endorsement before the oracle.
    for i, claim in enumerate(c.claims):
        items = concrete.get(claim, set())
        if len(c.claims) == 1:
            individual = judgment
        else:
            add(judgment, "assessedClaim", claim)
            individual = iri(graph.value + f"/claim/{i}")
            direct = {journal.one(item, "verdict").value for item in items}
            if not positive and verdict != "conditional":
                specific = next((v for v in ("conflict", "fail") if v in direct), "unknown")
                add(individual, TYPE, n("Judgment"))
                add(individual, GENERATED_BY, graph)
                for prop, value in dict(context, verdict=Literal(specific)).items():
                    add(individual, prop, value)
            else:
                record(individual)
                if observed.detail and verdict == "conditional":
                    add(individual, "condition", Literal(observed.detail))
            add(graph, "judgment", individual)
            add(individual, DERIVED, judgment)
        for item in items:
            add(individual, "executionJudgment", item)
            for proof in journal.values(item, "proof"):
                add(individual, "proof", proof)
            for evidence in journal.values(item, "evidence"):
                add(individual, "evidence", evidence)
            for limit in journal.values(item, "condition"):
                add(individual, "condition", limit)
        add(individual, "claim", claim)
        add(individual, "evidenceKind", c.f.one(claim, "evidenceKind"))
        add(graph, "claimJudgment", individual)
    for material in [c.oracle, *c.materials.values()]:
        add(graph, USED, material)
        add(graph, USED, c.f.one(material, "source"))
    for item in c.method_basis:
        add(graph, USED, item)
    for prop, value in c.comparison.items():
        add(judgment, prop, value)
    registry_entries = [
        Quad(graph, KIND, Literal("assessment"), REGISTRY),
        Quad(graph, n("graphDigest"), Literal(fingerprint(triples)), REGISTRY),
    ]
    if status in {"passed", "failed"}:
        registry_entries.append(Quad(iri(c.base), n("terminalAssessment"), graph, REGISTRY))
    dataset.extend([*triples, *registry_entries])
    return _result(dataset, graph)


def _result(dataset, graph):
    facts = Facts(dataset, [graph])
    judgment = facts.one(graph, "caseJudgment")
    result = {
        key: workflow._value(facts.one(judgment, key))
        for key in ("verdict", "positive", "stage", "code", "grade", "axis", "scope")
    }
    execution = facts.one(graph, "execution", True)
    if verifier := facts.one(judgment, "verifier", True):
        result["verifier"] = {
            "component": verifier.value,
            "graph": facts.one(judgment, "adopt").value,
            "version": facts.one(judgment, "verifierVersion").value,
            "digest": facts.one(judgment, "verifierDigest").value,
        }
    claims = sorted(facts.values(graph, "claimJudgment"), key=str)
    concrete = {}
    if execution:
        journal = workflow.Journal(dataset, execution)
        if run_judgment := journal.one(execution, "judgment", False):
            concrete = {r["judgment"]: r for r in claim_proofs.report(journal, run_judgment)}
            if verifier:
                result["decisions"] = inquiry.report(journal, run_judgment).get("decisions", [])
    results = []
    for item in claims:
        links = facts.values(item, "executionJudgment")
        for link in sorted(links, key=str) or [None]:
            results.append(
                {
                    **(concrete.get(link.value, {}) if link else {}),
                    "execution_judgment": link.value if link else None,
                    "claim": facts.one(item, "claim").value,
                    "judgment": item.value,
                    "scope": facts.one(item, "scope").value,
                    "verdict": facts.one(item, "verdict").value,
                    "positive": workflow._value(facts.one(item, "positive")),
                    "conditions": sorted(v.value for v in facts.values(item, "condition")),
                }
            )
    kinds = {kind.value for j in claims for kind in facts.values(j, "evidenceKind")}
    cert = facts.one(judgment, "certificate", True)
    return dict(
        result,
        certificate=cert.value if cert else None,
        limits=sorted(
            c.value
            for c in facts.values(judgment, "condition")
            | (facts.values(judgment, "reason") if result["verdict"] == "unknown" else set())
        ),
        status=facts.one(graph, "status").value,
        assessment_graph=graph.value,
        component_graph=facts.one(judgment, "componentGraph").value,
        implementation=facts.one(judgment, "implementation").value,
        implementation_graph=facts.one(judgment, "implementationGraph").value,
        implementation_version=facts.one(judgment, "implementationVersion").value,
        scope_version=facts.one(judgment, "scopeVersion").value,
        execution=execution.value if execution else None,
        judgment=judgment.value,
        evidence_kind=sorted(kinds),
        claim_judgments=[j.value for j in claims],
        claim_results=results,
    )
