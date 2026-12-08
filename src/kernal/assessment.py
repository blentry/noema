"""Run a pinned RDF case and publish evidence within its verified scope."""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from importlib.resources import files
import json

from pyoxigraph import Dataset, Literal, NamedNode, Quad

from . import material_values, route, scope_evidence, workflow
from .scope_evidence import Facts, iri
from .graph_workspace import KIND, REGISTRY, fingerprint
from .workflow import BLOB, PROV, TYPE, USED, n

DERIVED = NamedNode(PROV + "wasDerivedFrom")
GENERATED_BY = NamedNode(PROV + "wasGeneratedBy")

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


def _closure(db, case, allowed):
    owners = {
        q.graph_name
        for q in db.quads_for_pattern(case, TYPE, n("QualificationCase"), None)
        if q.graph_name in allowed
    }
    if len(owners) != 1:
        raise ValueError("Select exactly one graph defining the qualification case")
    owner = owners.pop()
    pending = {owner, *Facts(db, [owner]).values(case, "usesGraph")}
    pins = set()
    while pending:
        graph = pending.pop()
        if graph in pins:
            continue
        if graph not in allowed or not db.contains_named_graph(graph):
            raise ValueError(f"Missing pinned case dependency {graph}")
        pins.add(graph)
        facts = Facts(db, [graph])
        pending.update(facts.values(graph, "usesGraph"))
        for q in db.quads_for_pattern(None, TYPE, n("Component"), graph):
            pending.update(facts.values(q.subject, "usesGraph"))
    return pins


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
    graphs = {g: route._Facts(f.db, g) for g in case.pins}
    types = route._Types(graphs.values())

    def port(node):
        origins = [facts for facts in graphs.values() if facts.values(node, n("concept"))]
        if len(origins) != 1:
            raise ValueError(f"Ambiguous port definition for {node}")
        return route._read_port(origins[0], node)

    required = f.indexed(case.component, "inputPort", "portName")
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
        mismatch = route._match_port(point, target, bindings)
        if mismatch:
            return f"{key}: {mismatch}"
    for name, req in f.indexed(case.goal, "outputPort", "portName").items():
        required_type, target = port(req)
        actual_type, source = port(case.outputs[name])
        if types.path(actual_type, required_type) is None:
            return f"{name} requires {required_type}"
        mismatch = route._match_port(route._bound_output(source, bindings), target, bindings)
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
    def __init__(self, db, case, allowed, load):
        pins = _closure(db, case, allowed)
        f = self.f = Facts(db, pins)
        self.case, self.pins = case, pins
        self.component = f.one(case, "component")
        owners = [
            q.graph_name
            for q in db.quads_for_pattern(self.component, TYPE, n("Component"), None)
            if q.graph_name in pins
        ]
        if len(owners) != 1:
            raise ValueError("Case must select one component revision")
        self.component_graph = owners[0]
        self.scope = f.one(case, "scope")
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
        if self.axis not in ("integration", "verification", "validation", "uncertainty"):
            raise ValueError("Unknown qualification axis")
        self.version = f.one(self.component, "version")
        if f.one(case, "version") != self.version or f.one(self.scope, "version") != self.version:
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
        witness_owner = case if self.scope_kind == n("IntegerIntervalScope") else self.scope
        for m in f.values(witness_owner, "material"):
            key = f.one(f.one(m, "port"), "portName").value
            if key in self.materials:
                raise ValueError(f"Repeated input port {key}")
            self.materials[key] = m
        self.raw = {k: _read(f, m, load) for k, m in self.materials.items()}
        _read(f, self.oracle, load)
        self.outputs = f.indexed(self.component, "outputPort", "portName")
        requested = f.indexed(self.goal, "outputPort", "portName")
        if not requested.keys() <= self.outputs.keys():
            raise ValueError("Goal requests an undeclared component output")
        self.kinds = {f.one(c, "evidenceKind").value for c in self.claims}
        grades = [workflow._value(f.one(c, "minGrade")) for c in self.claims]
        if any(type(g) is not int or g < 0 for g in grades):
            raise ValueError("Evidence grades must be nonnegative integers")
        self.min_grade = max(grades)
        self.measurement_basis = set()
        self.comparison = {}
        # Bind executions and judgments to graph contents even in an unpublished in-memory Store.
        self.digests = {g: fingerprint(db.quads_for_pattern(None, None, None, g)) for g in pins}
        self.rules = _digest(
            b"".join(
                files("kernal").joinpath(name).read_bytes()
                for name in (
                    "assessment.py",
                    "material_values.py",
                    "route.py",
                    "workflow.py",
                    "scope_evidence.py",
                )
            )
        )
        key = json.dumps(
            [
                case.value,
                sorted((g.value, digest) for g, digest in self.digests.items()),
                self.rules,
            ]
        ).encode()
        self.base = "urn:noema:graph:assessment:" + sha256(key).hexdigest()
        self.plan = iri(self.base + "/plan")
        self.execution = iri(self.base + "/execution")
        self.verify = iri(self.base + "/oracle")
        self.entry = f.one(self.component, "entry")
        self.target = f.one(case, "target")
        self.realization = f.one(case, "realization")
        if self.target.value not in {"realization", "package"}:
            raise ValueError("Unknown qualification target")
        if n("Invoke") not in f.values(self.entry, TYPE):
            declared = f.one(self.entry, "realization", True)
            if declared is not None and declared != self.realization:
                raise ValueError("Qualification names a different realization")
        self.sources = {f.one(self.checker, "source")}
        self.sources.update(f.one(m, "source") for m in f.values(self.checker, "module"))

    def compile(self, save):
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
        add(invoke, "invokes", self.component)
        add(invoke, "usesGraph", self.component_graph)
        chain = []
        for i, (name, m) in enumerate(sorted(self.materials.items())):
            step = child(f"input/{i}")
            data(step, m, "input/" + name)
            chain.append(step)
            binding(invoke, "input", name, "input/" + name, i)
        chain.append(invoke)
        for i, name in enumerate(sorted(self.outputs)):
            binding(invoke, "output", name, "output/" + name, i)
        for required in f.values(self.component, "requiresCheck"):
            add(plan, "requiresCheck", required)
        for i, claim in enumerate(self.claims):
            step = child(f"claim/{i}")
            chain.append(step)
            add(step, TYPE, n("Check"))
            add(step, "claim", claim)
            add(plan, "requiresCheck", step)
            for j, name in enumerate(sorted(self.outputs)):
                binding(step, "input", name, "output/" + name, j)
        refstep = child("reference")
        data(refstep, self.oracle, "reference")
        check = self.verify
        chain.extend([refstep, check, child("final")])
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
        add(chain[-1], TYPE, n("Final"))
        add(plan, "entry", chain[0])
        for here, after in zip(chain, chain[1:]):
            add(here, "next", after)
        if self.f.db.contains_named_graph(plan):
            if Dataset(self.f.db.quads_for_pattern(None, None, None, plan)) != graph:
                raise ValueError("Conflicting immutable assessment plan")
        else:
            self.f.db.extend(graph)

    def source_overlap(self, program):
        for state in program.states.values():
            if state.kind == "Bound":
                refs = {state.source, *state.modules.values()}
                if any(iri(BLOB + r) in self.sources for r in refs):
                    return True
        return False

    def ancestors(self, materials):
        pending, visited = list(materials), set()
        while pending:
            item = pending.pop()
            if item not in visited:
                visited.add(item)
                pending.extend(self.f.values(item, DERIVED))
        return visited

    def lineage(self, materials, load):
        identities, origins = set(), set()
        for item in self.ancestors(materials):
            ref = self.f.one(item, "source")
            identities.add(_content_identity(workflow._raw(load, workflow._source(ref))))
            origins.update(self.f.values(item, "acquisitionId"))
        return identities, origins

    def observe(self, load, save):
        population_claim = any(
            scope_evidence.claim_predicate(self.f, c) == scope_evidence.SAMPLE for c in self.claims
        )
        if (
            self.scope_kind == n("IntegerIntervalScope") or population_claim
        ) and self.certificate is None:
            return Outcome("unknown", "certificate", "missing_certificate")
        if self.axis == "validation" and self.kinds != {"measurement"}:
            return Outcome("unknown", "validation", "measurement_required")
        mismatch = _interface(self)
        if mismatch:
            return Outcome("reject", "plan", "interface_mismatch", mismatch)
        self.compile(save)
        program = workflow.Program(self.f.db, self.plan, self.execution)
        if self.source_overlap(program):
            return Outcome("unknown", "oracle", "same_source")
        inputs, origins = self.lineage(self.materials.values(), load)
        reference, ref_origins = self.lineage([self.oracle], load)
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
            active = (
                [program.states[t.state] for t in journal.tokens().values()] if journal.head else []
            )
            target = len(active) == 1 and active[0].kind == "Bound"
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
            return Outcome("reject", "run", "interface_mismatch", mismatch)
        measured = None
        if self.axis == "validation":
            measured = self.measurement(result["data"], load)
            if measured.kind != "accept":
                return measured
        events = self.f.db.quads_for_pattern(None, TYPE, n("CheckEvidence"), self.execution)
        journal = Facts(self.f.db, [self.execution])
        for event in events:
            outcome = journal.one(event.subject, "outcome").value
            if outcome != "pass":
                oracle = journal.one(event.subject, "state") == self.verify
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
        if result["status"] != "completed" or result["accepted"] is not True:
            return Outcome("unknown", "run", result["status"])
        if conditional:
            return Outcome("conditional", "oracle", "independence_premise", conditional)
        if self.certificate is not None:
            try:
                self.checked_certificate = scope_evidence.verify_certificate(
                    self, result["data"], load
                )
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                ArithmeticError,
                SyntaxError,
                OSError,
            ) as exc:
                return Outcome("unknown", "certificate", "unverified_certificate", str(exc))
            if self.checked_certificate.get("premises"):
                return Outcome("conditional", "certificate", "conditional_on_sampling_design")
        return measured or Outcome("accept", "oracle", "pass")

    def measurement(self, outputs, load):
        """A measured output, its calibration and absolute uncertainty share one coordinate."""
        f = self.f
        try:
            obs = f.one(self.oracle, "measurement")
            error = f.one(self.oracle, "uncertainty")
            cal = f.one(error, "calibration")
            measured = f.one(obs, "material")
            for item in self.ancestors([measured, obs]):
                producers = f.values(item, GENERATED_BY)
                if Literal("simulation") in f.values(item, "evidenceKind") or any(
                    n("Simulation") in f.values(p, TYPE) for p in producers
                ):
                    raise ValueError("Simulated observations cannot supply physical evidence")
            name = f.one(obs, "portName").value
            pointer = f.one(obs, "pointer").value
            port = self.outputs[name]
            facet = f.indexed(port, "field", "pointer")[pointer] if pointer else port
            unit = f.one(obs, "hasUnit")
            instrument = f.one(obs, "instrument")
            if (
                n("Measurement") not in f.values(obs, TYPE)
                or n("Calibration") not in f.values(cal, TYPE)
                or n("AbsoluteErrorBound") not in f.values(error, TYPE)
                or f.one(error, "measurement") != obs
                or f.one(error, "hasUnit") != unit
                or f.one(cal, "hasUnit") != unit
                or f.one(cal, "instrument") != instrument
                or f.one(obs, "subjectInstance")
                != (f.one(facet, "subjectInstance", True) or f.one(port, "subjectInstance"))
                or f.one(facet, "hasUnit") != unit
            ):
                raise ValueError("Measurement coordinates do not match")
            for prop in (
                "role",
                "quantityKind",
                "property",
                "frame",
                "positiveDirection",
                "environment",
                "geometry",
                "protocol",
            ):
                if f.values(obs, prop) != (f.values(facet, prop) or f.values(port, prop)):
                    raise ValueError("Measurement coordinates do not match")
            acquisition = f.one(obs, "acquisitionId")
            if not acquisition.value.strip() or not f.one(obs, "method").value.strip():
                raise ValueError("Measurement requires an acquisition and method")
            basis = f.one(cal, "basis")
            workflow._raw(load, workflow._source(basis))
            self.measurement_basis.update(
                [obs, error, cal, basis, measured, f.one(measured, "source")]
            )
            data, origins = self.lineage(self.materials.values(), load)
            measured_data, measured_origins = self.lineage([measured], load)
            if data & measured_data or origins & (measured_origins | {acquisition}):
                raise ValueError("Observation contributed to the prediction")
            if any(
                not f.values(m, "acquisitionId") for m in self.ancestors(self.materials.values())
            ):
                raise ValueError("Input acquisition independence is unknown")
            value = material_values.number(
                material_values.at(_read(f, measured, load), f.one(obs, "observationPointer").value)
            )
            residual = abs(
                value
                - material_values.number(material_values.at(outputs["output/" + name], pointer))
            )
            radius = material_values.number(f.one(error, "bound").value)
            tolerance = material_values.number(f.one(self.oracle, "absoluteTolerance").value)
            if min(radius, tolerance) < 0:
                raise ValueError("Negative absolute bound")
            self.comparison.update(
                residual=Literal(str(residual)),
                uncertaintyBound=Literal(str(radius)),
                absoluteTolerance=Literal(str(tolerance)),
                hasUnit=unit,
                measurement=obs,
                uncertainty=error,
                calibration=cal,
            )
        except (KeyError, IndexError, TypeError, ValueError, ArithmeticError) as exc:
            return Outcome("unknown", "validation", "invalid_measurement", str(exc))
        if residual + radius <= tolerance:
            return Outcome("accept", "validation", "pass")
        if residual - radius > tolerance:
            return Outcome("reject", "validation", "measurement_mismatch")
        return Outcome("unknown", "validation", "uncertainty_overlap")


def assess(dataset, case_iri, graph_iris, *, load_blob, save_blob):
    """Return a JSON-compatible case outcome and atomically publish its RDF evidence graph.

    graph_iris is the explicit set of available revisions. Scope, claims and all code
    are selected from the case's pinned graph closure. A matching rejection passes the
    case with positive=False. Only independent, in-scope passes qualify a component.
    """
    c = Case(dataset, iri(case_iri), set(map(iri, graph_iris)), load_blob)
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
        status = "passed" if c.checked_certificate else "blocked"
        verdict = "conditional"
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
    if c.scope_kind == n("IntegerIntervalScope") and not c.checked_certificate:
        scope = iri(graph.value + "/witness-scope")
        add(scope, TYPE, n("FixedMaterialScope"))
        add(scope, "version", c.version)
        for material in c.materials.values():
            add(scope, "material", material)
        add(judgment, "requestedScope", c.scope)
    context = {
        "component": c.component,
        "componentGraph": c.component_graph,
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

    package = c.f.one(c.case, "package", True)
    if package is not None:
        context["package"] = package

    def record(node):
        add(node, TYPE, n("Judgment"))
        add(node, GENERATED_BY, graph)
        for prop, value in context.items():
            add(node, prop, value)

    record(judgment)
    if c.checked_certificate:
        cert = iri(graph.value + "/certificate")
        add(judgment, "certificate", cert)
        add(cert, TYPE, c.f.one(c.certificate, TYPE))
        add(cert, DERIVED, c.certificate)
        add(cert, "claim", c.claims[0])
        add(cert, "scope", scope)
        for key, value in c.checked_certificate.items():
            if key == "premises":
                for text in value:
                    add(cert, "condition", Literal(text))
                    add(judgment, "condition", Literal(text))
            elif isinstance(value, list):
                add(cert, key, Literal(json.dumps(value), datatype=workflow.JSON))
            else:
                add(cert, key, value if isinstance(value, NamedNode) else Literal(value))
    if observed.detail:
        add(
            judgment,
            "condition" if verdict == "conditional" else "reason",
            Literal(observed.detail),
        )
    if dataset.contains_named_graph(c.execution):
        add(graph, USED, c.execution)
        add(graph, "execution", c.execution)
        add(judgment, DERIVED, c.execution)
        journal = Facts(dataset, [c.execution])
        for q in dataset.quads_for_pattern(None, TYPE, n("CheckEvidence"), c.execution):
            add(judgment, "evidence", q.subject)
            if journal.one(q.subject, "state") == c.verify:
                for source in c.sources:
                    add(graph, USED, source)
    # Distinct claims can require different evidence kinds. A failed conjunction
    # does not refute each claim. Emit individual endorsements only for a full pass.
    for i, claim in enumerate(c.claims):
        if len(c.claims) == 1:
            individual = judgment
        else:
            add(judgment, "assessedClaim", claim)
            if not positive:
                continue
            individual = iri(graph.value + f"/claim/{i}")
            record(individual)
            add(graph, "judgment", individual)
            add(individual, DERIVED, judgment)
        add(individual, "claim", claim)
        add(individual, "evidenceKind", c.f.one(claim, "evidenceKind"))
        add(graph, "claimJudgment", individual)
    for material in [c.oracle, *c.materials.values()]:
        add(graph, USED, material)
        add(graph, USED, c.f.one(material, "source"))
    for item in c.measurement_basis:
        add(graph, USED, item)
    for prop, value in c.comparison.items():
        add(judgment, prop, value)
    registry_entries = [Quad(graph, KIND, Literal("assessment"), REGISTRY)]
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
    claims = sorted(facts.values(graph, "claimJudgment"), key=str)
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
        execution=execution.value if execution else None,
        judgment=judgment.value,
        evidence_kind=sorted(kinds),
        claim_judgments=[j.value for j in claims],
    )
