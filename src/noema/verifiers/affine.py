"""Prove the image of a direct integer affine binding over a closed interval."""

import ast
from fractions import Fraction

from pyoxigraph import Literal

from .. import material_values
from ..scope_evidence import (
    INTERVAL, TYPE, _blob, _claim_params, _expect_properties, _interval,
    _json_material, claim_predicate, n, require,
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


def verify(case, data, load):
    f, spec = case.f, case.certificate
    require(len(case.claims) == 1 and case.expect == "pass", "Coverage proves one positive claim")
    (claim,) = case.claims
    predicate = claim_predicate(f, claim)
    params = _claim_params(f, claim)
    kind = f.one(spec, TYPE)
    _expect_properties(f, spec, ())
    require(
        kind == n("IntegerAffineCertificate")
        and case.scope_kind == n("IntegerIntervalScope")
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
        "Input interface must enforce the named integer field",
    )
    for prop, endpoint in (("min", lo), ("max", hi)):
        bound = f.one(fields[pointer], prop, True)
        if bound is not None:
            limit = Fraction(bound.value)
            require(
                lo >= limit if prop == "min" else hi <= limit, "Domain exceeds input interface"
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
    require(not f.values(entry, "runtime") or f.values(entry, "runtime") == {n("Python")},
            "The affine proof requires the inspected Python source to be the executed binding")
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
    # The claim and both the producer/consumer output interfaces must hold over the domain.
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
            "The affine image exceeds a pinned output interface",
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
