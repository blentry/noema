"""Native certificate verification and conservative planning evidence.

entails(dataset, requirement, graph_iris, *, load_blob=None) checks an RDF
prerequisite against assessed judgments in the supplied named graphs. A pass
covers only the named claim, revision, realization, target, axis and evidence
kind at the requested scope. Conditional sampling requires explicit opt-in.

A case selects a certificate declaration with n:certificate. The Python oracle
attests its IRI and the declared scope in its result (passed, scope, certificate).
An n:IntegerAffineCertificate needs an n:IntegerIntervalScope with n:version,
n:port (component input port IRI), n:pointer, inclusive n:min/n:max and optionally
n:subjectInstance. Its witness n:material belongs to the case. The output.interval
claim binds port/min/max with ordinary n:hasParameter nodes.

An n:FinitePopulationCertificate uses the uncertainty axis and the original
n:FixedMaterialScope. The population.success_fraction claim pins input, port,
population_ref, sample_ids, alpha and minimum_fraction. population_ref is the
SHA-256 of the canonical JSON population ID list. sample_ids is an ordered
rdf:JSON list. Observation and population membership are checked against the
fixed source bytes. The graph records both sampling assumptions as conditions.
"""

from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json

from pyoxigraph import BlankNode, Literal, NamedNode, Quad

from . import knowledge, material_values, verifiers
from .graph_workspace import KIND, REGISTRY, fingerprint
from .governance import unavailable_graphs
from .rdf import NOEMA, RDF, RDF_TYPE as TYPE

INTERVAL = NamedNode("urn:noema:check:output.interval")
SAMPLE = NamedNode("urn:noema:check:population.success_fraction")
JSON = NamedNode(RDF + "JSON")
PROV = "http://www.w3.org/ns/prov#"
USED = NamedNode(PROV + "used")
GENERATED_BY = NamedNode(PROV + "wasGeneratedBy")


def n(local):
    return NamedNode(NOEMA + local)


def iri(value):
    return value if isinstance(value, NamedNode) else NamedNode(value)


class ScopeError(ValueError):
    """The supplied facts do not establish coverage."""


def require(condition, message):
    if not condition:
        raise ScopeError(message)


def json_digest(value):
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return "sha256:" + sha256(raw.encode()).hexdigest()


class Facts:
    def __init__(self, db, graphs):
        self.db = db
        self.graphs = graphs

    def values(self, subject, prop):
        pred = n(prop) if isinstance(prop, str) else prop
        return {
            q.object for g in self.graphs for q in self.db.quads_for_pattern(subject, pred, None, g)
        }

    def one(self, subject, prop, optional=False):
        values = self.values(subject, prop)
        if not values and optional:
            return None
        if len(values) != 1:
            raise ValueError(f"{subject} requires exactly one {prop}")
        return next(iter(values))

    def indexed(self, subject, prop, key):
        values = self.values(subject, prop)
        result = {self.one(v, key).value: v for v in values}
        if len(values) != len(result):
            raise ValueError(f"Duplicate {key} on {subject}")
        return result


def _expect_properties(facts, node, names):
    allowed = {n(name) for name in names}
    props = {
        q.predicate for g in facts.graphs for q in facts.db.quads_for_pattern(node, None, None, g)
    }
    require(
        not {p for p in props if p.value.startswith(NOEMA)} - allowed,
        f"Unsupported conditions on {node}",
    )


def _interval(facts, scope):
    _expect_properties(
        facts, scope, ("version", "port", "pointer", "min", "max", "subjectInstance")
    )
    port = facts.one(scope, "port")
    pointer = facts.one(scope, "pointer").value
    require(
        pointer.startswith("/") and pointer[1:].isidentifier(), "Expected a named integer field"
    )
    low, high = (Fraction(facts.one(scope, p).value) for p in ("min", "max"))
    require(low <= high, "Reversed input interval")
    return port, pointer, low, high, facts.one(scope, "subjectInstance", True)


def _parameter(facts, node):
    term = facts.one(node, "value")
    if isinstance(term, Literal) and term.datatype == JSON:
        return json.loads(term.value)
    return term.value


def _claim_params(facts, claim):
    return {
        key: _parameter(facts, v) for key, v in facts.indexed(claim, "hasParameter", "key").items()
    }


def _blob(ref, load):
    require(load is not None, "A pinned material reader is required")
    key = ref.value.removeprefix("urn:noema:blob:")
    require(
        ref.value == "urn:noema:blob:" + key and key.startswith("sha256:"), "Expected a pinned blob"
    )
    raw = load(key)
    require(
        isinstance(raw, bytes) and "sha256:" + sha256(raw).hexdigest() == key,
        "Pinned blob content differs",
    )
    return raw


def _json_material(facts, material, load):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "Duplicate JSON material field")
        return dict(pairs)

    media = facts.one(material, "mediaType").value.split(";")[0]
    require(media == "application/json" or media.endswith("+json"), "Expected a JSON material")
    return json.loads(
        _blob(facts.one(material, "source"), load),
        object_pairs_hook=unique,
        parse_float=Decimal,
        parse_constant=lambda s: _invalid_number(s),
    )


def _invalid_number(value):
    raise ScopeError(f"Invalid JSON number {value}")


def _value_key(value):
    if type(value) in (Decimal, int, float):
        return ("number", Fraction(str(value)))
    if isinstance(value, dict):
        return ("object", tuple(sorted((k, _value_key(v)) for k, v in value.items())))
    if isinstance(value, list):
        return ("array", tuple(map(_value_key, value)))
    return (type(value).__name__, value)


def claim_predicate(facts, claim):
    binding = facts.one(claim, "checker")
    terms = facts.values(claim, "predicate") | facts.values(binding, "predicate")
    if len(terms) > 1:
        raise ScopeError("Acceptance claim and checker predicates disagree")
    return next(iter(terms), None)


def _materials(f, scope):
    materials = {}
    for m in f.values(scope, "material"):
        name = f.one(f.one(m, "port"), "portName").value
        require(name not in materials, "Ambiguous fixed input")
        materials[name] = m
    return materials


def scope_kind(facts, scope):
    """Classify the scope declaration; inferred upper ontology types may also be present."""
    kinds = facts.values(scope, TYPE) & {
        n("FixedMaterialScope"),
        n("FixedValueScope"),
        n("IntegerIntervalScope"),
    }
    require(len(kinds) == 1, f"Expected one supported scope domain on {scope}")
    return next(iter(kinds))


def _port_signature(f, port):
    # Ignore the local names of port/field nodes, preserve all declaration coordinates.
    def facets(node):
        return frozenset(
            (q.predicate, q.object)
            for g in f.graphs
            for q in f.db.quads_for_pattern(node, None, None, g)
            if q.predicate not in {TYPE, n("field")}
        )

    return facets(port), frozenset(facets(field) for field in f.values(port, "field"))


def _matches_material(outer, a, inner, b, kind, load):
    for prop in (
        "mediaType",
        "acquisitionId",
        "partition",
        "usesGraph",
        NamedNode("http://www.w3.org/ns/prov#wasDerivedFrom"),
        NamedNode("http://www.w3.org/ns/prov#wasGeneratedBy"),
    ):
        if outer.values(a, prop) != inner.values(b, prop):
            return False
    if _port_signature(outer, outer.one(a, "port")) != _port_signature(inner, inner.one(b, "port")):
        return False
    if kind == n("FixedMaterialScope") and a != b:
        return False
    if outer.one(a, "source") == inner.one(b, "source"):
        return True
    return kind == n("FixedValueScope") and (
        _value_key(_json_material(outer, a, load)) == _value_key(_json_material(inner, b, load))
    )


def _contains(outer, asserted, inner, requested, load):
    if outer.one(asserted, "version") != inner.one(requested, "version"):
        return False
    outer_kind, inner_kind = scope_kind(outer, asserted), scope_kind(inner, requested)
    fixed = {n("FixedMaterialScope"), n("FixedValueScope")}
    for facts, scope, kind in ((outer, asserted, outer_kind), (inner, requested, inner_kind)):
        if kind in fixed:
            _expect_properties(facts, scope, ("version", "material"))
    if outer_kind in fixed:
        if inner_kind not in fixed or (
            outer_kind == n("FixedMaterialScope") and inner_kind != outer_kind
        ):
            return False
        a, b = _materials(outer, asserted), _materials(inner, requested)
        return a.keys() == b.keys() and all(
            _matches_material(outer, m, inner, b[k], outer_kind, load) for k, m in a.items()
        )
    if outer_kind != n("IntegerIntervalScope"):
        return False
    port, path, lo, hi, subject = _interval(outer, asserted)
    if inner_kind == outer_kind:
        other, pointer, left, right, identity = _interval(inner, requested)
        return (
            other == port
            and pointer == path
            and _port_signature(inner, other) == _port_signature(outer, port)
            and (subject is None or identity == subject)
            and lo <= left <= right <= hi
        )
    if inner_kind not in fixed:
        return False
    name = outer.one(port, "portName").value
    fixed_inputs = _materials(inner, requested)
    if set(fixed_inputs) != {name}:
        return False
    mat = fixed_inputs[name]
    offered = inner.one(mat, "port")
    if subject is not None and inner.one(offered, "subjectInstance", True) != subject:
        return False
    # Check the actual typed input against the exact component declaration that was proved.
    def read(facts, node):
        names = [
            g
            for g in facts.graphs
            if next(facts.db.quads_for_pattern(node, n("concept"), None, g), None)
        ]
        require(len(names) == 1, "Port definition must have one owner")
        return knowledge.read_port(knowledge.Facts(facts.db, names[0]), node)

    required_concept, target = read(outer, port)
    concept, actual = read(inner, offered)
    value = _json_material(inner, mat, load)
    point = material_values.point_port(actual, target, value)
    integer = material_values.at(value, path)
    return (
        knowledge.Types(knowledge.Facts(inner.db, g) for g in inner.graphs).path(
            concept, required_concept
        ) is not None
        and knowledge.match_port(point, target, {}) is None
        and type(integer) is int
        and lo <= integer <= hi
    )


def entails(dataset, requirement, graph_iris, *, load_blob=None):
    """Return pass only if a registered assessment covers this exact prerequisite.

    The selected graphs include the declaration graph, its material/component
    graphs, and the assessment graphs to consider. IRI-only declarations and
    unassessed cases supply no evidence. Limits accompany conditional passes.
    """
    unknown = {"status": "unknown", "judgment": None, "assessment_graph": None}
    selected = set(map(iri, graph_iris)) - set(map(iri, unavailable_graphs(dataset)))
    req = requirement if isinstance(requirement, BlankNode) else iri(requirement)
    assessed_graphs = {
        g for g in selected if Quad(g, KIND, Literal("assessment"), REGISTRY) in dataset
    }
    declared_graphs = selected - assessed_graphs
    try:
        owners = [
            g
            for g in declared_graphs
            if next(dataset.quads_for_pattern(req, n("claim"), None, g), None)
        ]
        require(len(owners) == 1, "Evidence prerequisite must have one declaring graph")
        request = Facts(dataset, owners)
        context = {
            p: request.one(req, p)
            for p in (
                "component",
                "componentGraph",
                "claim",
                "target",
                "realization",
                "axis",
                "evidenceKind",
            )
        }
        if context["target"] == Literal("package") or request.values(req, "package"):
            context["package"] = request.one(req, "package")
        goal_scope = request.one(req, "scope")
        goal = Facts(dataset, declared_graphs)
        _expect_properties(
            request, req, (*context, "scope", "scopeVersion", "minGrade", "version",
                           "implementation", "implementationGraph", "implementationVersion",
                           "acceptConditional")
        )
        minimum = request.one(req, "minGrade")
        require(
            minimum.datatype == Literal(0).datatype and int(minimum.value) >= 0,
            "Invalid minimum grade",
        )
        revision = context["componentGraph"]
        require(revision in selected, "Missing selected component revision")
        version = Facts(dataset, [revision]).one(context["component"], "version")
        specified_version = request.one(req, "version", True)
        require(
            specified_version in (None, version), "Requested version differs from component graph"
        )
        impl, impl_graph = (request.one(req, prop, True) for prop in ("implementation", "implementationGraph"))
        require((impl is None) == (impl_graph is None), "An implementation and its revision must be selected together")
        impl, impl_graph = impl or context["component"], impl_graph or revision
        require(impl_graph in selected, "Missing selected implementation graph")
        impl_facts = Facts(dataset, [impl_graph])
        if (impl, impl_graph) != (context["component"], revision):
            require(impl_facts.values(impl, "implements") == {context["component"]}
                    and impl_facts.values(impl, "componentGraph") == {revision},
                    "Implementation belongs to a different component revision")
        impl_version = impl_facts.one(impl, "version")
        require(request.one(req, "implementationVersion", True) in (None, impl_version),
                "Requested implementation version differs from the pinned graph")
        scope_version = goal.one(goal_scope, "version")
        require(request.one(req, "scopeVersion", True) in (None, scope_version),
                "Requested scope version differs from the declared scope")
        context.update(implementation=impl, implementationGraph=impl_graph,
                       implementationVersion=impl_version, scopeVersion=scope_version)
        opt_in = request.one(req, "acceptConditional", True)
        require(
            opt_in in (None, Literal(True), Literal(False)), "Invalid conditional evidence policy"
        )

        passes, limits, checked = [], set(), {}
        counterexamples = set()
        for graph in sorted(assessed_graphs, key=str):
            facts = Facts(dataset, [graph])
            registered = Facts(dataset, [REGISTRY]).values(graph, "graphDigest")
            if registered != {
                Literal(fingerprint(dataset.quads_for_pattern(None, None, None, graph)))
            }:
                limits.add("The registered assessment content digest differs")
                continue
            if (
                n("Assessment") not in facts.values(graph, TYPE)
                or not facts.values(graph, "rulesDigest")
                or facts.one(graph, "status") not in {Literal("passed"), Literal("failed")}
                or facts.one(graph, "caseJudgment") not in facts.values(graph, "judgment")
                or not facts.values(graph, USED)
            ):
                limits.add("The registered graph is not a complete assessment record")
                continue
            execution = facts.one(graph, "execution", True)
            for j in sorted(facts.values(graph, "claimJudgment"), key=str):
                if (
                    n("Judgment") not in facts.values(j, TYPE)
                    or facts.values(j, GENERATED_BY) != {graph}
                    or j not in facts.values(graph, "judgment")
                ):
                    limits.add("A claim judgment lacks assessment provenance")
                    continue
                if any(facts.values(j, prop) != {term} for prop, term in context.items()):
                    continue
                if facts.one(j, "version") != version:
                    continue
                pins = facts.values(graph, "usesGraph")
                if not {revision, impl_graph} <= pins or not pins <= declared_graphs:
                    limits.add("Assessment dependencies are outside the selected graphs")
                    continue
                for pin in pins:
                    if pin not in checked:
                        checked[pin] = Literal(
                            fingerprint(dataset.quads_for_pattern(None, None, None, pin))
                        )
                if any(facts.values(pin, "graphDigest") != {checked[pin]} for pin in pins):
                    limits.add("A pinned assessment dependency has changed")
                    continue
                if execution is not None:
                    if execution not in checked:
                        checked[execution] = Literal(
                            fingerprint(dataset.quads_for_pattern(None, None, None, execution))
                        )
                    if facts.values(graph, "executionDigest") != {checked[execution]}:
                        limits.add("The execution supporting the assessment has changed")
                        continue
                scope = facts.one(j, "scope")
                asserted = Facts(dataset, pins | {graph})
                verdict = facts.one(j, "verdict")
                if facts.one(j, "expectedOutcome") != Literal("pass"):
                    continue
                if int(facts.one(j, "grade").value) < int(minimum.value):
                    limits.add("Observed grade is below the requested minimum")
                    continue
                if not _contains(asserted, scope, goal, goal_scope, load_blob):
                    if verdict in {Literal("fail"), Literal("conflict")} and _overlap(
                        asserted, scope, goal, goal_scope, load_blob
                    ):
                        counterexamples.add(j.value)
                    continue
                if verdict in {Literal("fail"), Literal("conflict")}:
                    counterexamples.add(j.value)
                    continue
                if verdict in {Literal("pass"), Literal("conditional")}:
                    if execution is None or execution not in facts.values(graph, USED):
                        limits.add("A positive judgment has no recorded execution")
                        continue
                    journal = Facts(dataset, [execution])
                    run_judgment = journal.one(execution, "judgment", True)
                    if (
                        journal.one(execution, "status", True) != Literal("completed")
                        or journal.one(execution, "executesPlan", True) is None
                        or run_judgment is None
                        or journal.one(run_judgment, "accepted", True) != Literal(True)
                    ):
                        limits.add("The recorded execution has no accepted completed judgment")
                        continue
                    links = facts.values(j, "executionJudgment")
                    if not links or not links <= journal.values(run_judgment, "claimJudgment"):
                        limits.add("The assessment does not identify the checked claim")
                        continue
                    if not any(_verified_claim(journal, link, context, scope) for link in links):
                        limits.add("The execution proof does not establish this exact claim")
                        continue
                conditions = sorted(x.value for x in facts.values(j, "condition"))
                conditional = verdict == Literal("conditional")
                cert = facts.one(j, "certificate", True)
                if cert is not None or context["axis"] == Literal("validation"):
                    pin = verifiers.selected(facts, j)
                    if pin is None:
                        limits.add("An explicitly pinned verifier is required")
                        continue
                    method = pin["verifier"]
                    if (
                        context["axis"] == Literal("validation")
                        and method != "urn:noema:verifier:measurement"
                    ):
                        limits.add("Measurement has no matching verifier")
                        continue
                    if cert is not None:
                        expected = {
                            n("IntegerAffineCertificate"): "urn:noema:verifier:integer-affine",
                            n(
                                "FinitePopulationCertificate"
                            ): "urn:noema:verifier:finite-population",
                        }
                        if expected.get(facts.one(cert, TYPE)) != method:
                            limits.add("Certificate has no matching verifier")
                            continue
                if cert is not None and (
                    facts.values(cert, "claim") != {context["claim"]}
                    or facts.values(cert, "scope") != {scope}
                ):
                    limits.add("Certificate claim or scope differs from the judgment")
                    continue
                if scope_kind(asserted, scope) == n("IntegerIntervalScope") and (
                    cert is None or facts.values(cert, TYPE) != {n("IntegerAffineCertificate")}
                ):
                    limits.add("The interval has no verified affine certificate")
                    continue
                if conditional:
                    if (
                        not conditions
                        or cert is None
                        or facts.values(cert, TYPE) != {n("FinitePopulationCertificate")}
                    ):
                        continue
                    if opt_in != Literal(True):
                        limits.update(conditions)
                        continue
                elif (
                    conditions
                    or verdict != Literal("pass")
                    or facts.one(j, "positive") != Literal(True)
                ):
                    continue
                passes.append(
                    (conditional, j.value, graph.value, conditions, cert.value if cert else None)
                )
        if counterexamples:
            return dict(
                unknown,
                status="conflict" if passes else "fail",
                judgments=sorted(counterexamples | {item[1] for item in passes}),
                limits=["An assessed counterexample intersects this scope"],
            )
        if passes:
            _, judgment, graph, conditions, witness = min(passes)
            return {
                "status": "pass",
                "judgment": judgment,
                "assessment_graph": graph,
                "witness": witness,
                "limits": conditions,
            }
        return dict(
            unknown, limits=sorted(limits) or ["No assessed judgment entails the requested scope"]
        )
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ValueError,
        OSError,
        ArithmeticError,
    ) as exc:
        return dict(unknown, limits=[str(exc)])


def _verified_claim(journal, item, context, scope):
    instance = journal.one(item, "claimInstance")
    keys = ("claim", "component", "componentGraph", "implementation", "implementationGraph")
    return (
        journal.values(item, "verdict") == {Literal("pass")}
        and not journal.values(item, "condition")
        and journal.values(instance, "scope") == {scope}
        and all(journal.values(instance, key) == {context[key]} for key in keys)
        and not journal.values(instance, "supersededBy")
        and any(
            journal.values(proof, "claimInstance") == {instance}
            and journal.values(proof, "outcome") == {Literal("pass")}
            and journal.values(proof, "evidence") & journal.values(item, "evidence")
            for proof in journal.values(item, "proof")
        )
    )


def _overlap(a, outer, b, inner, load):
    if _contains(b, inner, a, outer, load):
        return True
    if scope_kind(a, outer) == scope_kind(b, inner) == n("IntegerIntervalScope"):
        p, x, lo, hi, s = _interval(a, outer)
        q, y, left, right, t = _interval(b, inner)
        return (
            p == q
            and x == y
            and (s is None or t is None or s == t)
            and max(lo, left) <= min(hi, right)
        )
    return False
