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

import ast
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
from math import comb

from pyoxigraph import BlankNode, Literal, NamedNode, Quad

from . import material_values
from .graph_workspace import KIND, REGISTRY, fingerprint
from .rdf import NOEMA, RDF, RDF_TYPE as TYPE

INTERVAL = NamedNode("urn:noema:check:output.interval")
SAMPLE = NamedNode("urn:noema:check:population.success_fraction")
JSON = NamedNode(RDF + "JSON")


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


def _integer(value):
    require(type(value) is int, "This certificate requires integers")
    return value


def _affine(node, input_name, port, field):
    if isinstance(node, ast.Constant):
        return 0, _integer(node.value)
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Subscript)
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == input_name
        and isinstance(node.value.slice, ast.Constant)
        and node.value.slice.value == port
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == field
    ):
        return 1, 0
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        a, b = _affine(node.operand, input_name, port, field)
        return -a, -b
    require(isinstance(node, ast.BinOp), "Unsupported operation in the affine source")
    a, b = _affine(node.left, input_name, port, field)
    c, d = _affine(node.right, input_name, port, field)
    if isinstance(node.op, ast.Add):
        return a + c, b + d
    if isinstance(node.op, ast.Sub):
        return a - c, b - d
    require(isinstance(node.op, ast.Mult) and a * c == 0, "Expected an integer affine expression")
    return a * d + b * c, b * d


def _coefficients(raw, function, name, field, params):
    module = ast.parse(raw)
    require(
        len(module.body) == 1 and isinstance(module.body[0], ast.FunctionDef),
        "Expected one pure function",
    )
    fn = module.body[0]
    args = fn.args
    require(
        fn.name == function
        and not fn.decorator_list
        and len(args.args) == 2
        and not args.defaults
        and not args.kwonlyargs
        and not args.posonlyargs
        and not args.vararg
        and not args.kwarg
        and not getattr(fn, "type_params", ())
        and fn.returns is None
        and all(arg.annotation is None for arg in args.args)
        and len(fn.body) == 1
        and isinstance(fn.body[0], ast.Return),
        "Unsupported affine function",
    )
    out = fn.body[0].value
    require(
        set(params) == {"port", "min", "max"}
        and isinstance(out, ast.Dict)
        and len(out.keys) == 1
        and isinstance(out.keys[0], ast.Constant)
        and out.keys[0].value == params["port"],
        "The proof must target the declared output port",
    )
    return _affine(out.values[0], args.args[0].arg, name, field)


def sample_result(raw, params):
    """Invert an exact hypergeometric upper tail for a preselected sample without replacement."""
    require(
        set(params)
        == {"port", "input", "population_ref", "sample_ids", "alpha", "minimum_fraction"},
        "Incomplete finite-population sampling protocol",
    )
    require(isinstance(raw, dict), "Expected raw population and observations")
    rows = raw["observations"]
    require(
        isinstance(rows, list)
        and rows
        and all(
            isinstance(row, dict)
            and set(row) == {"id", "success"}
            and isinstance(row["id"], str)
            and type(row["success"]) is bool
            for row in rows
        ),
        "Expected observations with definite binary outcomes",
    )
    ids = params["sample_ids"]
    require(
        isinstance(ids, list) and ids == [row["id"] for row in rows] and len(set(ids)) == len(ids),
        "Missing, repeated or unplanned sampling units",
    )
    population = raw["population"]
    require(
        isinstance(population, list)
        and all(isinstance(i, str) and i for i in population)
        and len(population) == len(set(population))
        and set(ids) <= set(population),
        "The sample must belong to a unique finite population",
    )

    require(
        json_digest(population) == params["population_ref"],
        "Population differs from the fixed protocol",
    )
    alpha, minimum = (material_values.number(params[k]) for k in ("alpha", "minimum_fraction"))
    require(0 < alpha < 1 and 0 < minimum <= 1, "Invalid sampling confidence or target")
    size, n, k = len(population), len(rows), sum(r["success"] for r in rows)
    # Under the null K < N*minimum, the largest upper-tail probability occurs
    # at the largest admissible K. Test that value, with exact integer counts.
    product = size * minimum
    null_max = (product.numerator - 1) // product.denominator
    count = sum(
        comb(null_max, i) * comb(size - null_max, n - i)
        for i in range(max(k, n - (size - null_max)), min(null_max, n) + 1)
    )
    p = Fraction(count, comb(size, n))
    return {
        "method": "finite_population_hypergeometric",
        "population_ref": params["population_ref"],
        "sample_ids": ids,
        "successes": k,
        "sample_size": n,
        "population_size": size,
        "null_max_successes": null_max,
        "p_value": str(p),
        "alpha": str(alpha),
        "minimum_fraction": str(minimum),
        "supported": p <= alpha,
        "premises": [
            "sample IDs selected uniformly without replacement before outcomes",
            "one correctly classified outcome per sampled unit, all sampled units retained",
        ],
    }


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


def verify_certificate(case, data, load):
    """Validate the RDF specification against the actual target source or observed raw sample.

    Only an IntegerIntervalScope case can request an IntegerAffineCertificate. Its
    demonstration material is attached to the case. FinitePopulationCertificate
    uses a FixedMaterialScope; the sampling protocol is pinned on the claim.
    """
    f, spec = case.f, case.certificate
    require(len(case.claims) == 1 and case.expect == "pass", "Coverage proves one positive claim")
    (claim,) = case.claims
    predicate = claim_predicate(f, claim)
    params = _claim_params(f, claim)
    kind = f.one(spec, TYPE)
    _expect_properties(f, spec, ())
    if kind == n("IntegerAffineCertificate"):
        require(
            case.scope_kind == n("IntegerIntervalScope")
            and case.axis == "verification"
            and case.target == Literal("realization")
            and predicate == INTERVAL,
            "Affine coverage needs an explicitly declared integer interval and output.interval",
        )
        port, pointer, lo, hi, subject = _interval(f, case.scope)
        name = f.one(port, "portName").value
        require(
            f.values(case.component, "inputPort") == {port} and set(case.materials) == {name},
            "Expected the selected component's sole input port",
        )
        fields = f.indexed(port, "field", "pointer")
        require(
            pointer in fields and f.one(fields[pointer], "valueType") == Literal("integer"),
            "Input contract must enforce the named integer field",
        )
        for prop, endpoint in (("min", lo), ("max", hi)):
            bound = f.one(fields[pointer], prop, True)
            if bound is not None:
                limit = Fraction(bound.value)
                require(
                    lo >= limit if prop == "min" else hi <= limit, "Domain exceeds input contract"
                )
        witness = _json_material(f, case.materials[name], load)
        observed = material_values.at(witness, pointer)
        require(
            type(observed) is int and lo <= observed <= hi,
            "Witness lies outside the integer domain",
        )
        offered = f.one(case.materials[name], "port")
        require(
            subject is None or subject == f.one(offered, "subjectInstance", True),
            "Witness subject differs from the interval declaration",
        )
        entry = case.entry
        require(n("Bound") in f.values(entry, TYPE), "Affine coverage requires a direct Bound")
        require(
            not any(
                f.values(entry, p) for p in ("parameters", "resultKey", "module", "hasParameter")
            ),
            "Affine source must be a plain integer calculation",
        )
        output = params["port"]
        require(set(case.outputs) == {output}, "The certificate must bind the sole output")
        for direction, key in (("input", name), ("output", output)):
            bindings = f.indexed(entry, direction, "portName")
            require(
                not bindings
                or (set(bindings) == {key} and f.one(bindings[key], "dataKey").value == key),
                "Affine input/output remapping changes the proved expression",
            )
        # A downstream Bound/Invoke or guard can replace the proven value or reject other inputs.
        require(
            n("Final") in f.values(f.one(entry, "next"), TYPE),
            "Expected a single complete affine calculation",
        )
        source = f.one(entry, "source")
        function = f.one(entry, "function", True)
        a, b = _coefficients(
            _blob(source, load), function.value if function else "run", name, pointer[1:], params
        )
        lower, upper = sorted((a * lo + b, a * hi + b))
        require(
            Fraction(params["min"]) <= lower <= upper <= Fraction(params["max"]),
            "The affine image exceeds the requested output interval",
        )
        # The claim and both the producer/consumer output contracts must hold over the domain.
        for output_port in {case.outputs[output]} | f.values(case.goal, "outputPort"):
            require(
                not f.values(output_port, "field"), "An affine scalar cannot supply nested fields"
            )
            kind = f.one(output_port, "valueType", True)
            require(
                kind in (None, Literal("integer"), Literal("number")), "Incompatible scalar output"
            )
            out_min, out_max = (f.one(output_port, p, True) for p in ("min", "max"))
            require(
                (out_min is None or Fraction(out_min.value) <= lower)
                and (out_max is None or upper <= Fraction(out_max.value)),
                "The affine image exceeds a pinned output contract",
            )
        actual = data["output/" + output]
        require(
            type(actual) is int and actual == a * observed + b,
            "Output disagrees with the checked source",
        )
        return {
            "method": "integer_affine",
            "source": source,
            "inputPort": port,
            "pointer": pointer,
            "inputMin": str(lo),
            "inputMax": str(hi),
            "coefficient": str(a),
            "intercept": str(b),
            "outputMin": str(lower),
            "outputMax": str(upper),
            "outputPort": case.outputs[output],
        }
    require(
        kind == n("FinitePopulationCertificate")
        and predicate == SAMPLE
        and case.axis == "uncertainty"
        and case.scope_kind == n("FixedMaterialScope"),
        "Population inference requires a fixed sample and uncertainty axis",
    )
    material = case.materials[params["input"]]
    sample = _json_material(f, material, load)
    require(
        _value_key(sample) == _value_key(data["output/" + params["port"]]),
        "Reported observations differ from the fixed input sample",
    )
    result = sample_result(sample, params)
    require(result["supported"], "The sample does not establish the requested success fraction")
    return {
        "method": result["method"],
        "inputMaterial": material,
        "source": f.one(material, "source"),
        "populationDigest": result["population_ref"],
        "sampleIds": result["sample_ids"],
        "successes": result["successes"],
        "sampleSize": result["sample_size"],
        "populationSize": result["population_size"],
        "nullMaxSuccesses": result["null_max_successes"],
        "pValue": result["p_value"],
        "alpha": result["alpha"],
        "minimumFraction": result["minimum_fraction"],
        "inference": "conditional_on_sampling_design",
        "premises": result["premises"],
    }


def _materials(f, scope):
    materials = {}
    for m in f.values(scope, "material"):
        name = f.one(f.one(m, "port"), "portName").value
        require(name not in materials, "Ambiguous fixed input")
        materials[name] = m
    return materials


def scope_kind(facts, scope):
    """Classify the scope contract; inferred upper ontology types may also be present."""
    kinds = facts.values(scope, TYPE) & {
        n("FixedMaterialScope"),
        n("FixedValueScope"),
        n("IntegerIntervalScope"),
    }
    require(len(kinds) == 1, f"Expected one supported scope domain on {scope}")
    return next(iter(kinds))


def _port_signature(f, port):
    # Ignore the local names of port/field nodes, preserve all contract coordinates.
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
    # Check the actual typed input against the exact component contract that was proved.
    from . import route

    def read(facts, node):
        names = [
            g
            for g in facts.graphs
            if next(facts.db.quads_for_pattern(node, n("concept"), None, g), None)
        ]
        require(len(names) == 1, "Port definition must have one owner")
        return route._read_port(route._Facts(facts.db, names[0]), node)

    required_concept, target = read(outer, port)
    concept, actual = read(inner, offered)
    value = _json_material(inner, mat, load)
    point = material_values.point_port(actual, target, value)
    integer = material_values.at(value, path)
    return (
        concept == required_concept
        and route._match_port(point, target, {}) is None
        and type(integer) is int
        and lo <= integer <= hi
    )


def entails(dataset, requirement, graph_iris, *, load_blob=None):
    """Return pass only if a registered assessment covers this exact prerequisite.

    The selected graphs include the declaration graph, its material/contract
    graphs, and the assessment graphs to consider. IRI-only declarations and
    unassessed cases supply no evidence. Limits accompany conditional passes.
    """
    unknown = {"status": "unknown", "judgment": None, "assessment_graph": None}
    selected = set(map(iri, graph_iris))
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
            request, req, (*context, "scope", "minGrade", "version", "acceptConditional")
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
        opt_in = request.one(req, "acceptConditional", True)
        require(
            opt_in in (None, Literal(True), Literal(False)), "Invalid conditional evidence policy"
        )

        passes, limits, checked = [], set(), {}
        for graph in sorted(assessed_graphs, key=str):
            facts = Facts(dataset, [graph])
            for j in sorted(facts.values(graph, "claimJudgment"), key=str):
                if any(facts.values(j, prop) != {term} for prop, term in context.items()):
                    continue
                if facts.one(j, "version") != version:
                    continue
                pins = facts.values(graph, "usesGraph")
                if revision not in pins or not pins <= declared_graphs:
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
                scope = facts.one(j, "scope")
                asserted = Facts(dataset, pins | {graph})
                verdict = facts.one(j, "verdict")
                if facts.one(j, "expectedOutcome") != Literal("pass"):
                    continue
                if not _contains(asserted, scope, goal, goal_scope, load_blob):
                    if verdict == Literal("fail") and _overlap(
                        asserted, scope, goal, goal_scope, load_blob
                    ):
                        return dict(
                            unknown, limits=["An assessed counterexample intersects this scope"]
                        )
                    continue
                if verdict == Literal("fail"):
                    return dict(unknown, limits=["An assessed counterexample covers this scope"])
                if int(facts.one(j, "grade").value) < int(minimum.value):
                    limits.add("Observed grade is below the requested minimum")
                    continue
                conditions = sorted(x.value for x in facts.values(j, "condition"))
                conditional = verdict == Literal("conditional")
                cert = facts.one(j, "certificate", True)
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
                elif verdict != Literal("pass") or facts.one(j, "positive") != Literal(True):
                    continue
                passes.append(
                    (conditional, j.value, graph.value, conditions, cert.value if cert else None)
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
