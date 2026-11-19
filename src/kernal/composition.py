"""Finite component synthesis with goal constraints and independent contract checks.

SMT encodings below are derived execution data. MMT remains the mathematical authority.
"""

import time
from copy import deepcopy

import cvc5
from cvc5 import Kind

from . import native_math as math
from .state import ResearchError


def render(node):
    return (
        node if isinstance(node, str) else "(" + " ".join(render(x) for x in node) + ")"
    )


def executable(node):
    """Lower Boolean implication into the pure Python expression fragment."""
    if isinstance(node, str):
        return node
    op, *args = node
    args = [executable(x) for x in args]
    if op == "=>":
        return ["or", ["not", args[0]], args[1]]
    if op in ("and", "or") and len(args) == 1:
        return args[0]
    return [op, *args]


def substitute(node, values):
    return (
        values.get(node, node)
        if isinstance(node, str)
        else [node[0], *(substitute(x, values) for x in node[1:])]
    )


def conjunction(*nodes):
    values = [n for n in nodes if n != "true"]
    return "true" if not values else values[0] if len(values) == 1 else ["and", *values]


def translated(node, names):
    return {
        "expression": render(node),
        "parameters": [{"name": n, "smt_name": n, "sort": "Int"} for n in names],
        "sort": "Bool",
    }


def instantiate(term, args):
    if len(args) != len(term["parameters"]):
        raise ResearchError("contract arity mismatch")
    return substitute(
        math.read_smt(term["expression"]),
        {p["smt_name"]: a for p, a in zip(term["parameters"], args)},
    )


def check(node, names, timeout, record, role):
    result = math.check(translated(node, names), timeout)
    if str(result["result"]).startswith("unknown"):
        result = {**result, "raw_result": result["result"], "result": "unknown"}
    record.setdefault("method_results", []).append({"role": role, **result})
    return result


def constants(node):
    if isinstance(node, str):
        try:
            return {int(node)}
        except ValueError:
            return set()
    return set().union(*(constants(x) for x in node[1:]))


def affine(coefficients, values, offset):
    terms = []
    for c, v in zip(coefficients, values):
        c = str(c)
        if c == "0":
            continue
        terms.append(v if c == "1" else ["*", c, v])
    if str(offset) != "0" or not terms:
        terms.append(str(offset))
    return terms[0] if len(terms) == 1 else ["+", *terms]


def validate_graph(graph, providers, inputs):
    seen = set(inputs)
    for index, node in enumerate(graph["nodes"]):
        if node["id"] in seen or node["id"] != "n" + str(index):
            raise ResearchError("duplicate or noncanonical DAG node")
        if node["provider"] not in providers:
            raise ResearchError("unknown component")
        if len(node["arguments"]) != providers[node["provider"]]["arity"]:
            raise ResearchError("component arity mismatch")
        for arg in node["arguments"]:
            if any(v not in seen for v in arg["variables"]):
                raise ResearchError("cyclic or undefined DAG input")
            if len(arg["variables"]) != len(arg["coefficients"]):
                raise ResearchError("invalid affine binding")
        seen.add(node["id"])
    if graph["output"]["variable"] not in seen:
        raise ResearchError("undefined DAG output")


def expressions(graph, providers, names):
    validate_graph(graph, providers, names)
    values = {n: n for n in names}
    requirements, guarantees = [], []
    for node in graph["nodes"]:
        provider = providers[node["provider"]]
        args = [
            affine(a["coefficients"], [values[v] for v in a["variables"]], a["offset"])
            for a in node["arguments"]
        ]
        requirements.append(instantiate(provider["pre"], args))
        requirements.extend(
            instantiate(c, args) for c in provider.get("conditions", [])
        )
        body = instantiate(provider["body"], args)
        values[node["id"]] = body
        guarantees.append(instantiate(provider["post"], [*args, body]))
    out = graph["output"]
    return (
        affine([out["coefficient"]], [values[out["variable"]]], out["offset"]),
        requirements,
        guarantees,
    )


def verify_graph(graph, providers, target, timeout, record):
    """Check actual node domains, directional contracts, and final body separately."""
    names, domain, post = target["names"], target["domain"], target["post"]
    body, requirements, _ = expressions(graph, providers, names)
    actual = substitute(post, {"answer": body})
    guard = conjunction(*requirements, actual)
    scope = check(domain, names, timeout(), record, "target_domain")
    if scope["result"] != "sat":
        return {"status": "unknown" if scope["result"] == "unknown" else "empty_domain"}
    partial = check(
        conjunction(domain, guard), names, timeout(), record, "conditional_domain"
    )
    if partial["result"] != "sat":
        return {
            "status": "unknown" if partial["result"] == "unknown" else "inapplicable"
        }
    counterexample = check(
        conjunction(domain, ["not", guard]),
        names,
        timeout(),
        record,
        "candidate_coverage",
    )
    if counterexample["result"] == "unknown":
        return {"status": "unknown"}
    local_domain = (
        domain if counterexample["result"] == "unsat" else conjunction(domain, guard)
    )
    values = {n: n for n in names}
    context, all_names, obligations = local_domain, list(names), []
    for node in graph["nodes"]:
        p = providers[node["provider"]]
        args = [
            affine(a["coefficients"], [values[v] for v in a["variables"]], a["offset"])
            for a in node["arguments"]
        ]
        need = conjunction(
            instantiate(p["pre"], args),
            *(instantiate(c, args) for c in p.get("conditions", [])),
        )
        verdict = check(
            conjunction(context, ["not", need]),
            all_names,
            timeout(),
            record,
            "node_applicability:" + node["id"],
        )
        obligations.append(
            {
                "node": node["id"],
                "kind": "source_applicability",
                "assessment": verdict["result"],
            }
        )
        if verdict["result"] != "unsat":
            return {
                "status": "unknown"
                if verdict["result"] == "unknown"
                else "contract_gap",
                "obligations": obligations,
            }
        y = "_node_" + node["id"]
        all_names.append(y)
        values[node["id"]] = y
        context = conjunction(context, instantiate(p["post"], [*args, y]))
    out = graph["output"]
    abstract_body = affine(
        [out["coefficient"]], [values[out["variable"]]], out["offset"]
    )
    bridge = check(
        conjunction(context, ["not", substitute(post, {"answer": abstract_body})]),
        all_names,
        timeout(),
        record,
        "contract_bridge",
    )
    if bridge["result"] != "unsat":
        return {
            "status": "unknown" if bridge["result"] == "unknown" else "contract_gap",
            "obligations": obligations,
        }
    final = check(
        conjunction(local_domain, ["not", actual]),
        names,
        timeout(),
        record,
        "final_expression",
    )
    if final["result"] != "unsat":
        return {"status": "unknown"}
    return {
        "status": "supported" if counterexample["result"] == "unsat" else "conditional",
        "body": body,
        "guard": guard,
        "counterexample": counterexample.get("model"),
        "obligations": obligations,
        "graph": deepcopy(graph),
    }


def synthesize_graph(
    providers, target, layer, samples, blocked, timeout_ms, *, nodes=None
):
    """Finite SMT model of topology and affine slots; fixed-coefficient products only.

    At a sample, every multiplication has a concrete coefficient via finite ite choices.
    Final universal verification is deliberately performed by verify_graph separately.
    """
    deadline = time.monotonic() + timeout_ms / 1000

    def remaining():
        ms = int((deadline - time.monotonic()) * 1000)
        if ms <= 0:
            raise TimeoutError("component synthesis budget exhausted")
        return ms

    keys = sorted(providers)
    n = nodes or layer
    if not keys:
        return None, {"result": "unavailable"}
    names = target["names"]
    arity = max(providers[k]["arity"] for k in keys)
    literals = (
        constants(target["domain"])
        | constants(target["post"])
        | set(map(int, target.get("parameters", {}).values()))
    )
    options = sorted(set(range(-layer, layer + 1)) | literals)
    tm = cvc5.TermManager()
    solver = cvc5.Solver(tm)
    solver.setLogic("QF_LIA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(max(1, timeout_ms)))
    vs = {}

    def integer(n):
        text = str(n)
        if text.startswith("(- ") and text.endswith(")"):
            text = "-" + text[3:-1]
        return tm.mkInteger(text)

    def op(kind, *args):
        return tm.mkTerm(kind, *args)

    def choice(name, size):
        v = tm.mkConst(tm.getIntegerSort(), name)
        vs[name] = v
        solver.assertFormula(
            op(Kind.AND, op(Kind.GEQ, v, integer(0)), op(Kind.LT, v, integer(size)))
        )
        return v

    def select(v, terms):
        out = terms[-1]
        for i in range(len(terms) - 2, -1, -1):
            out = op(Kind.ITE, op(Kind.EQUAL, v, integer(i)), terms[i], out)
        return out

    selectors = [choice("component_" + str(i), len(keys)) for i in range(n)]
    mappings = []
    for i in range(n):
        mappings.append(
            [
                [
                    choice(f"a_{i}_{j}_{k}", len(options))
                    for k in range(len(names) + i + 1)
                ]
                for j in range(arity)
            ]
        )
    zero_index = options.index(0)
    # A layer bounds both magnitude and the number of participating variables.
    # Increasing the layer eventually admits every affine vector in the declared
    # finite coefficient set. Sparse layers prevent irrelevant dense candidates.
    for i in range(n):
        for coeffs in mappings[i]:
            nonzero = [
                op(
                    Kind.ITE,
                    op(Kind.EQUAL, c, integer(zero_index)),
                    integer(0),
                    integer(1),
                )
                for c in coeffs[:-1]
            ]
            count = nonzero[0] if len(nonzero) == 1 else op(Kind.ADD, *nonzero)
            solver.assertFormula(op(Kind.LEQ, count, integer(layer)))
    for i in range(n):
        for component_index, key in enumerate(keys):
            for j in range(providers[key]["arity"], arity):
                for coefficient in mappings[i][j]:
                    solver.assertFormula(
                        op(
                            Kind.IMPLIES,
                            op(Kind.EQUAL, selectors[i], integer(component_index)),
                            op(Kind.EQUAL, coefficient, integer(zero_index)),
                        )
                    )
    oc = choice("out_coefficient", len(options))
    ob = choice("out_offset", len(options))
    for sample in samples:
        remaining()
        values = [integer(sample[name]) for name in names]
        for i in range(n):
            args = []
            for coeffs in mappings[i]:
                terms = [
                    select(c, [op(Kind.MULT, integer(a), v) for a in options])
                    for c, v in zip(coeffs[:-1], values)
                ]
                terms.append(select(coeffs[-1], [integer(a) for a in options]))
                args.append(terms[0] if len(terms) == 1 else op(Kind.ADD, *terms))
            bodies = []
            for key in keys:
                p = providers[key]
                env = {
                    param["smt_name"]: arg
                    for param, arg in zip(p["body"]["parameters"], args)
                }
                bodies.append(
                    math.smt_term(tm, math.read_smt(p["body"]["expression"]), env)
                )
                envpre = {
                    param["smt_name"]: arg
                    for param, arg in zip(p["pre"]["parameters"], args)
                }
                pre = math.smt_term(tm, math.read_smt(p["pre"]["expression"]), envpre)
                cond = [
                    math.smt_term(
                        tm,
                        math.read_smt(c["expression"]),
                        {v["smt_name"]: a for v, a in zip(c["parameters"], args)},
                    )
                    for c in p.get("conditions", [])
                ]
                required = op(Kind.AND, pre, *cond) if cond else pre
                solver.assertFormula(
                    op(
                        Kind.IMPLIES,
                        op(Kind.EQUAL, selectors[i], integer(keys.index(key))),
                        required,
                    )
                )
            values.append(select(selectors[i], bodies))
        output = op(
            Kind.ADD,
            select(oc, [op(Kind.MULT, integer(a), values[-1]) for a in options]),
            select(ob, [integer(a) for a in options]),
        )
        env = {name: integer(sample[name]) for name in names}
        env["answer"] = output
        solver.assertFormula(math.smt_term(tm, target["post"], env))
    for model in blocked:
        if set(model) == set(vs):
            solver.assertFormula(
                op(
                    Kind.NOT,
                    op(
                        Kind.AND,
                        *[op(Kind.EQUAL, vs[k], integer(v)) for k, v in model.items()],
                    ),
                )
            )
    solver.setOption("tlimit-per", str(remaining()))
    result = solver.checkSat()
    evidence = {
        "solver": "cvc5",
        "version": cvc5.__version__,
        "result": str(result),
        "layer": layer,
        "node_count": n,
        "coefficient_options": list(map(str, options)),
        "sample_count": len(samples),
        "blocked_count": len(blocked),
        "assertions": [str(x) for x in solver.getAssertions()],
        "variables": list(vs),
        "timeout_ms": timeout_ms,
    }
    if not result.isSat():
        return None, evidence
    model = {k: int(solver.getValue(v).getIntegerValue()) for k, v in vs.items()}
    graph = {
        "schema": 1,
        "nodes": [],
        "output": {
            "variable": "n" + str(n - 1),
            "coefficient": str(options[model["out_coefficient"]]),
            "offset": str(options[model["out_offset"]]),
        },
    }
    for i in range(n):
        key = keys[model["component_" + str(i)]]
        graph["nodes"].append(
            {
                "id": "n" + str(i),
                "provider": key,
                "arguments": [
                    {
                        "variables": [*names, *["n" + str(k) for k in range(i)]],
                        "coefficients": [
                            str(options[model[f"a_{i}_{j}_{k}"]])
                            for k in range(len(names) + i)
                        ],
                        "offset": str(options[model[f"a_{i}_{j}_{len(names) + i}"]]),
                    }
                    for j in range(providers[key]["arity"])
                ],
            }
        )
    return graph, evidence | {"model": model}
