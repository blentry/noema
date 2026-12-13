"""Lossless, declared changes of representation on a single connection."""

from dataclasses import replace
from fractions import Fraction
import json

from pyoxigraph import Literal, NamedNode

from .knowledge import n
from .material_values import at, number
from .rdf import RDF_TYPE


def conversions(facts):
    for node, row in facts.rows.items():
        if n("ExactConversion") not in row.get(RDF_TYPE, ()):
            continue
        def one(key):
            terms = row.get(n(key), ())
            if len(terms) != 1:
                raise ValueError(f"Expected one {key} for {node}")
            return next(iter(terms))
        scale = Fraction(one("multiplier").value)
        shift = Fraction(one("offset").value) if n("offset") in row else Fraction(0)
        if scale <= 0 or not isinstance(node, NamedNode):
            raise ValueError("Conversions require a named rule and a positive exact scale")
        yield (one("fromUnit"), one("toUnit"), one("quantityKind"), one("role")), {
            "graph": facts.graph.value, "rule": node.value, "scale": str(scale), "shift": str(shift)
        }


def adapt(source, target, rules):
    if not source or not target:
        return source, None
    facets = {p: fields.copy() for p, fields in source.facets.items()}
    expected = target.facets[""]
    current = facets[""]
    before, after = current.get("unitCode"), expected.get("unitCode")
    if before and after and before != after:
        options = rules.get((before, after, current.get("quantityKind"), current.get("role")), ())
        if (len(options) != 1 or current.get("valueType") not in (Literal("integer"), Literal("number"))
                or "hasUnit" in current or "resourceState" in current):
            return source, None
        (rule,) = options
        current["unitCode"] = after
        scale, shift = Fraction(rule["scale"]), Fraction(rule["shift"])
        for key in ("min", "max"):
            if key in current:
                current[key] = current[key] * scale + shift
        if scale.denominator != 1 or shift.denominator != 1:
            current["valueType"] = Literal("number")
        return replace(source, facets=facets), rule
    fields = {p: f["sourcePointer"].value for p, f in target.facets.items() if "sourcePointer" in f}
    if fields:
        if (current.get("valueType") != Literal("object") or "resourceState" in current or
            any(not p.startswith("/") or p.count("/") != 1 or s not in facets for p, s in fields.items())):
            return source, None
        for path, src in fields.items():
            facets[path] = {**source.facets[src], "sourcePointer": Literal(src)}
        return replace(source, facets=facets), {"fields": fields}
    return source, None


def apply(values, rule):
    value = values["input"]
    if "pointer" in rule:
        result = at(value, rule["pointer"])
    elif "fields" in rule:
        result = dict(value)
        for path, source in rule["fields"].items():
            result[path[1:].replace("~1", "/").replace("~0", "~")] = at(value, source)
    else:
        exact = number(value) * Fraction(rule["scale"]) + Fraction(rule["shift"])
        result = int(exact) if exact.denominator == 1 else float(exact)
        if number(result) != exact:
            raise ValueError("Unit conversion is not lossless in this JSON representation")
    return {"output": result}


def emit(add, state, successor, source_key, target_key, rule):
    add(state, RDF_TYPE, n("Bound"))
    add(state, n("next"), successor)
    add(state, n("connection"), Literal(json.dumps(rule, sort_keys=True),
        datatype=NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON")))
    for side, key in (("input", source_key), ("output", target_key)):
        port = NamedNode(f"{state.value}/{side}")
        add(state, n(side), port)
        add(port, n("portName"), Literal(side))
        add(port, n("dataKey"), Literal(key))
