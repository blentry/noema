"""Check the returned certificates independently of the producing component."""

import ast
from fractions import Fraction
from hashlib import sha256
import json
from math import comb


def measurement(values, parameters):
    request, report = values["request"], values["report"]
    observed, radius, tolerance = (
        Fraction(str(request[k])) for k in ("observed", "bound", "tolerance")
    )
    value = Fraction(str(values["actual"]))
    lower, upper = observed - radius, observed + radius
    left, right = value - tolerance, value + tolerance
    if left <= lower and upper <= right:
        expected = "pass"
    elif right < lower or left > upper:
        expected = "fail"
    else:
        expected = "unknown"
    return (
        min(radius, tolerance) >= 0
        and report["decision"]["verdict"] == expected
        and report["comparison"]
        == {
            "residual": str(abs(observed - value)),
            "uncertaintyBound": str(radius),
            "absoluteTolerance": str(tolerance),
        }
    )


def sampling(values, parameters):
    report, request = values["report"], values["request"]
    decision, protocol = report["decision"], request["parameters"]
    if decision["verdict"] == "unknown":
        return "conditions" not in decision
    sample = request["sample"]
    ids, population = protocol["sample_ids"], sample["population"]
    digest = sha256(
        json.dumps(population, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    rows = sample["observations"]
    if (
        values["actual"] != sample
        or protocol["population_ref"] != "sha256:" + digest
        or ids != [r["id"] for r in rows]
        or not set(ids) <= set(population)
        or len(set(population)) != len(population)
        or len(set(ids)) != len(ids)
        or not all(type(r["success"]) is bool for r in rows)
    ):
        return False
    size, draws = len(population), len(ids)
    successes = sum(r["success"] for r in rows)
    minimum = Fraction(str(protocol["minimum_fraction"]))
    alpha = Fraction(str(protocol["alpha"]))
    null = -(-size * minimum // 1) - 1
    # Fix the sample and count success assignments instead of counting samples.
    tail = sum(
        comb(draws, i) * comb(size - draws, null - i)
        for i in range(successes, min(draws, null) + 1)
    )
    probability = Fraction(tail, comb(size, null))
    cert = report["certificate"]
    return (
        decision["verdict"] == "pass"
        and len(decision["conditions"]) == 2
        and 0 < minimum <= 1
        and 0 < alpha < 1
        and probability <= alpha
        and cert["sampleIds"] == ids
        and cert["successes"] == successes
        and cert["populationDigest"] == protocol["population_ref"]
        and cert["sampleSize"] == draws
        and cert["populationSize"] == size
        and cert["nullMaxSuccesses"] == null
        and cert["pValue"] == str(probability)
        and cert["alpha"] == str(alpha)
        and cert["minimumFraction"] == str(minimum)
    )


def affine(values, parameters):
    report, request = values["report"], values["request"]
    if report["decision"]["verdict"] == "unknown":
        return "certificate" not in report
    cert, output = report["certificate"], request["output"]
    (fn,) = ast.parse(request["source"]).body
    (result,) = fn.body
    (expression,) = result.value.values
    (port,) = result.value.keys

    # Re-evaluate endpoints; a subexpression may be constant after cancellation.
    def evaluate(node, x):
        match node:
            case ast.Constant(value=v) if type(v) is int:
                return v, False
            case ast.Subscript(
                ast.Subscript(ast.Name(name), ast.Constant(key)), ast.Constant(field)
            ):
                if (name, key, "/" + field) == (
                    fn.args.args[0].arg,
                    request["input"],
                    request["pointer"],
                ):
                    return x, True
            case ast.UnaryOp(ast.USub(), child):
                value, variable = evaluate(child, x)
                return -value, variable
            case ast.BinOp(left, op, right):
                a, u = evaluate(left, x)
                b, v = evaluate(right, x)
                if isinstance(op, ast.Add):
                    return a + b, u or v
                if isinstance(op, ast.Sub):
                    return a - b, u or v
                if isinstance(op, ast.Mult):
                    if u and v:
                        u = evaluate(left, 0)[0] != evaluate(left, 1)[0]
                        v = evaluate(right, 0)[0] != evaluate(right, 1)[0]
                    if not (u and v):
                        return a * b, u or v
        raise ValueError("Outside the affine fragment")

    intercept = evaluate(expression, 0)[0]
    coefficient = evaluate(expression, 1)[0] - intercept
    left, right = Fraction(request["min"]), Fraction(request["max"])
    low, high = sorted(evaluate(expression, x)[0] for x in (left, right))
    return (
        report["decision"]["verdict"] == "pass"
        and fn.name == request["function"]
        and port.value == output["port"]
        and cert["pointer"] == request["pointer"]
        and (cert["inputMin"], cert["inputMax"]) == (str(left), str(right))
        and (cert["outputMin"], cert["outputMax"]) == (str(low), str(high))
        and (cert["coefficient"], cert["intercept"]) == (str(coefficient), str(intercept))
        and left <= request["witness"] <= right
        and Fraction(output["min"]) <= low <= high <= Fraction(output["max"])
        and values["actual"] == evaluate(expression, request["witness"])[0]
    )
