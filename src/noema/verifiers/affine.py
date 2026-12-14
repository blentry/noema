"""Prove the image of a direct integer affine binding over a closed interval."""

import ast
from fractions import Fraction
from io import BytesIO
from tokenize import detect_encoding

from pyoxigraph import Literal

from noema import knowledge, material_values
from noema.scope_evidence import (
    TYPE,
    _blob,
    _claim_params,
    _expect_properties,
    _materials,
    _json_material,
    _port_signature,
    claim_predicate,
    n,
    require,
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


def overlaps(a, outer, b, inner):
    p, x, lo, hi, s = _interval(a, outer)
    q, y, left, right, t = _interval(b, inner)
    return (
        p == q
        and x == y
        and (s is None or t is None or s == t)
        and _port_signature(a, p) == _port_signature(b, q)
        and max(lo, left) <= min(hi, right)
    )


def contains(outer, asserted, inner, requested, *, point, load):
    port, path, lo, hi, subject = _interval(outer, asserted)
    if not point:
        other, pointer, left, right, identity = _interval(inner, requested)
        return (
            other == port
            and pointer == path
            and _port_signature(inner, other) == _port_signature(outer, port)
            and (subject is None or identity == subject)
            and lo <= left <= right <= hi
        )
    name = outer.one(port, "portName").value
    fixed_inputs = _materials(inner, requested)
    if set(fixed_inputs) != {name}:
        return False
    mat = fixed_inputs[name]
    offered = inner.one(mat, "port")
    if subject is not None and inner.one(offered, "subjectInstance", True) != subject:
        return False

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
    typed = material_values.point_port(actual, target, value)
    integer = material_values.at(value, path)
    return (
        knowledge.Types(knowledge.Facts(inner.db, g) for g in inner.graphs).path(
            concept, required_concept
        )
        is not None
        and knowledge.match_port(typed, target, {}) is None
        and type(integer) is int
        and lo <= integer <= hi
    )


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


def prepare(case, load):
    f, spec = case.f, case.certificate
    require(len(case.claims) == 1 and case.expect == "pass", "Coverage proves one positive claim")
    (claim,) = case.claims
    predicate = claim_predicate(f, claim)
    params = _claim_params(f, claim)
    _expect_properties(f, spec, ())
    require(
        case.scope_kind.value == case.verifier.policy["domain"]
        and case.target == Literal("realization")
        and predicate is not None
        and predicate.value == case.verifier.assertion["relation"],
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
        "Input interface must enforce the named integer field",
    )
    for prop, endpoint in (("min", lo), ("max", hi)):
        bound = f.one(fields[pointer], prop, True)
        if bound is not None:
            limit = Fraction(bound.value)
            require(lo >= limit if prop == "min" else hi <= limit, "Domain exceeds input interface")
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
        not any(f.values(entry, p) for p in ("parameters", "resultKey", "module", "hasParameter")),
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
    require(
        not f.values(entry, "runtime") or f.values(entry, "runtime") == {n("Python")},
        "The affine proof requires the inspected Python source to be the executed binding",
    )
    source = f.one(entry, "source")
    function = f.one(entry, "function", True)
    require(set(params) == {"port", "min", "max"}, "Incomplete affine claim")
    minimum, maximum = Fraction(params["min"]), Fraction(params["max"])
    # The claim and both the producer/consumer output interfaces must hold over the domain.
    for output_port in {case.outputs[output]} | f.values(case.goal, "outputPort"):
        require(not f.values(output_port, "field"), "An affine scalar cannot supply nested fields")
        kind = f.one(output_port, "valueType", True)
        require(kind in (None, Literal("integer"), Literal("number")), "Incompatible scalar output")
        out_min, out_max = (f.one(output_port, p, True) for p in ("min", "max"))
        if out_min is not None:
            minimum = max(minimum, Fraction(out_min.value))
        if out_max is not None:
            maximum = min(maximum, Fraction(out_max.value))
    case.certificate_basis.update(source=source, inputPort=port, outputPort=case.outputs[output])
    raw = _blob(source, load)
    encoding, _ = detect_encoding(BytesIO(raw).readline)
    return (
        {
            "source": raw.decode(encoding),
            "function": function.value if function else "run",
            "input": name,
            "pointer": pointer,
            "min": str(lo),
            "max": str(hi),
            "witness": observed,
            "output": {"port": output, "min": str(minimum), "max": str(maximum)},
        },
        output,
        "",
    )


def _prove(request, actual):
    pointer = request["pointer"]
    require(
        pointer.startswith("/") and pointer[1:].isidentifier(), "Expected a named integer field"
    )
    lo, hi = Fraction(request["min"]), Fraction(request["max"])
    observed = _integer(request["witness"])
    require(lo <= observed <= hi, "Witness lies outside the integer domain")
    params = request["output"]
    a, b = _coefficients(
        request["source"], request["function"], request["input"], pointer[1:], params
    )
    lower, upper = sorted((a * lo + b, a * hi + b))
    require(
        Fraction(params["min"]) <= lower <= upper <= Fraction(params["max"]),
        "The affine image exceeds the requested output interval",
    )
    require(
        type(actual) is int and actual == a * observed + b,
        "Output disagrees with the checked source",
    )
    return {
        "method": "integer_affine",
        "pointer": pointer,
        "inputMin": str(lo),
        "inputMax": str(hi),
        "coefficient": str(a),
        "intercept": str(b),
        "outputMin": str(lower),
        "outputMax": str(upper),
    }


def run(values, parameters):
    try:
        certificate = _prove(values["request"], values["actual"])
    except (SyntaxError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        return {
            "report": {
                "decision": {
                    "verdict": "unknown",
                    "code": "unverified_certificate",
                    "detail": str(exc),
                }
            }
        }
    return {"report": {"decision": {"verdict": "pass"}, "certificate": certificate}}
