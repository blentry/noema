"""Recheck narrow, explicit analytical and design-based statistical coverage claims."""

import ast
from fractions import Fraction
from math import comb

from .qualification_scope import contains
from .store import Problem

INTERVAL = "urn:noema:check:output.interval"
SAMPLE = "urn:noema:check:population.success_fraction"


def require(condition, message):
    if not condition:
        raise Problem("invalid_request", message)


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


def affine_certificate(store, case, impl, scope, certificate, observed_inputs):
    require(
        case["axis"] == "verification" and len(case["goal"]["acceptance"]) == 1,
        "The affine rule proves one numerical verification predicate",
    )
    claim = case["goal"]["acceptance"][0]
    require(
        claim["check_ref"] == INTERVAL, "The affine proof requires the output interval predicate"
    )
    require(set(certificate) == {"method", "input", "field"}, "Unexpected affine proof fields")
    name = certificate["input"]
    field = certificate["field"]
    require(isinstance(field, str) and field.isidentifier(), "Expected one named integer field")
    pointer = "/" + field
    require(
        set(observed_inputs) == {name}
        and isinstance(observed_inputs[name], dict)
        and type(observed_inputs[name].get(field)) is int,
        "Expected one integer input",
    )
    require(
        set(scope) <= {"ranges", "subjects"}
        and set(scope["ranges"]) == {name}
        and set(scope["ranges"][name]) == {pointer},
        "The analytical range must constrain the scalar input",
    )
    comp = store.get(case["component_ref"])
    require(
        len(comp["interface"]["inputs"]) == 1
        and comp["interface"]["inputs"][0].get("fields", {}).get(pointer, {}).get("value")
        == "integer",
        "The frozen interface must enforce an integer input",
    )
    require(
        impl["kind"] == "bound" and not impl.get("parameters"),
        "Expected a plain bound integer calculation",
    )
    module = ast.parse(store.read(impl["executor_digest"]))
    require(
        len(module.body) == 1 and isinstance(module.body[0], ast.FunctionDef),
        "Expected one pure function",
    )
    fn = module.body[0]
    args = fn.args
    require(
        fn.name == impl["binding"].get("function", "run")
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
    params = claim["parameters"]
    require(
        set(params) == {"port", "min", "max"}
        and isinstance(out, ast.Dict)
        and len(out.keys) == 1
        and isinstance(out.keys[0], ast.Constant)
        and out.keys[0].value == params["port"],
        "The proof must target the declared output port",
    )
    a, b = _affine(out.values[0], args.args[0].arg, name, field)
    domain = scope["ranges"][name][pointer]
    lo, hi = Fraction(domain["min"]), Fraction(domain["max"])
    bounds = sorted((a * lo + b, a * hi + b))
    require(
        Fraction(params["min"]) <= bounds[0] <= bounds[1] <= Fraction(params["max"]),
        "The affine image exceeds the declared output interval",
    )
    return {
        "method": "integer_affine",
        "source_ref": impl["executor_digest"],
        "input": name,
        "coefficients": [str(a), str(b)],
        "output_bounds": [str(x) for x in bounds],
    }


def sample_result(raw, params):
    """Invert an exact hypergeometric upper tail for a preselected sample without replacement."""
    require(
        set(params)
        == {"port", "input", "population_ref", "sample_ids", "alpha", "minimum_fraction"},
        "Incomplete finite-population sampling protocol",
    )
    rows = raw["observations"]
    require(
        isinstance(rows, list)
        and rows
        and all(set(row) == {"id", "success"} and type(row["success"]) is bool for row in rows),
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
    from .store import digest

    require(
        digest(population) == params["population_ref"], "Population differs from the fixed protocol"
    )
    alpha, minimum = Fraction(params["alpha"]), Fraction(params["minimum_fraction"])
    require(0 < alpha < 1 and 0 < minimum <= 1, "Invalid sampling confidence or target")
    size, n, k = len(population), len(rows), sum(r["success"] for r in rows)
    # Under the null K < N*minimum, the largest upper-tail probability occurs
    # at the largest admissible K. Test that value, with exact integer counts.
    product = size * minimum
    null_max = (product.numerator - 1) // product.denominator
    count = sum(comb(null_max, i) * comb(size - null_max, n - i) for i in range(k, n + 1))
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


def statistical_certificate(store, case, scope, certificate, material_inputs, outputs):
    require(
        set(certificate) == {"method"}
        and len(case["goal"]["acceptance"]) == 1
        and case["axis"] == "uncertainty",
        "Expected one uncertainty-axis population claim",
    )
    claim = case["goal"]["acceptance"][0]
    require(claim["check_ref"] == SAMPLE, "The method must match the declared population claim")
    params = claim["parameters"]
    measure = material_inputs[params["input"]]
    require(
        store.put(outputs[params["port"]]) == store.put(measure),
        "Statistical outcomes differ from the frozen raw sample",
    )
    inputs = {store.get(r)["port"]["name"]: r for r in case["material_refs"]}
    require(
        contains(store, {"inputs": inputs}, scope),
        "This statistical claim binds the actual population and sample",
    )
    result = sample_result(measure, params)
    require(result["supported"], "The sample does not establish the requested success fraction")
    return dict(
        result, input_ref=inputs[params["input"]], inference="conditional_on_sampling_design"
    )
