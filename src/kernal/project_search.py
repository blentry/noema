"""Search backwards from deliverables. Every queued choice can be stored and resumed."""

from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
import operator
from functools import cache
from urllib.parse import urlparse

from . import semantics
from .composition import PlanError, unique_assignment
from .store import Problem, digest

OPS = {"<": operator.lt, "<=": operator.le, "==": operator.eq, ">=": operator.ge, ">": operator.gt}


def port(spec):
    return {"type": spec} if isinstance(spec, str) else spec


@cache
def _registered_type(identifier):
    return bool(urlparse(identifier).scheme)


def mismatch(source, target):
    left, right = port(source), port(target)
    if not (_registered_type(left["type"]) and _registered_type(right["type"])):
        if left["type"] != right["type"]:
            return f"type requires {right['type']!r}, supplied {left['type']!r}"
        left = {k: v for k, v in left.items() if k != "type"}
        right = {k: v for k, v in right.items() if k != "type"}
    return semantics.facet_mismatch(left, right)


def matches(source, target):
    return mismatch(source, target) is None


def start(outputs):
    return {
        "needs": [["$goal", str(i), spec] for i, spec in enumerate(outputs)],
        "calls": {},
        "bindings": {},
    }


def definition(manifest, route, instance):
    return manifest["steps"][route["calls"][instance]]


def _ancestor_definitions(consumer, state):
    """A call may appear in parallel branches. Recursive recipes require a bounded solver."""
    pending = [consumer]
    visited = set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        pending.extend(
            destination.rsplit("/", 1)[0]
            for destination, (supplier, _) in state["bindings"].items()
            if supplier == node
        )
    return {state["calls"][node] for node in visited if node in state["calls"]}


def supply_mismatch(offered, required):
    source, target = port(offered), port(required)
    if "bind" in source.get("subject", {}) and "subject" in target:
        target = {k: v for k, v in target.items() if k != "subject"}
    return mismatch(source, target)


def offers(manifest):
    for name, item in manifest["materials"].items():
        yield ["material", name], item["type"]
    for name, step in manifest["steps"].items():
        for output, offered in step["outputs"].items():
            if step.get("interface"):
                registered = next(p for p in step["interface"]["outputs"] if p["name"] == output)
                offered = {**registered, **port(offered)}
                if step.get("map"):
                    offered.pop("fields", None)
                    offered.pop("possible_output", None)
            yield [name, output], offered


def registered_source(offered, required):
    # A mapped sequence can use a local collection name. Only the row's representation
    # and structural JSON types can be established by decoding the row itself.
    actual = dict(offered)
    if not _registered_type(actual["type"]):
        actual["type"] = required["type"]
    fields = dict(actual.get("fields", {}))
    for path, facet in required.get("fields", {}).items():
        if set(facet) == {"value"}:
            fields.setdefault(path, facet)
    if fields:
        actual["fields"] = fields
    return actual


def resolve_ports(step, actual):
    bindings = {}
    for name, requested in step["inputs"].items():
        if not matches(actual[name], requested):
            raise Problem("interface_mismatch", f"{step['id']}.{name}: incompatible source")
    semantics.bind_subjects([(actual[n], port(p)) for n, p in step["inputs"].items()], bindings)
    declared = {n: port(p) for n, p in step["outputs"].items()}
    interface = step.get("interface")
    if interface:
        pairs = []
        for required in interface["inputs"]:
            supplied = registered_source(actual[required["name"]], required)
            mismatch = semantics.facet_mismatch(supplied, required)
            if mismatch:
                raise Problem("interface_mismatch", f"{step['id']}.{required['name']}: {mismatch}")
            pairs.append((supplied, required))
        semantics.bind_subjects(pairs, bindings)
        for registered in interface["outputs"]:
            name = registered["name"]
            produced = semantics.bound_port(registered, bindings)
            expected = semantics.bound_port(declared[name], bindings)
            if not _registered_type(expected["type"]):
                expected = dict(expected, type=produced["type"])
            if not matches(produced, expected):
                raise Problem(
                    "interface_mismatch", f"{step['id']}.{name}: unsupported output facets"
                )
            declared[name] = dict(produced, type=declared[name]["type"])
            if step.get("map"):
                # The registered field paths refer to individual rows of the resulting array.
                declared[name].pop("fields", None)
                declared[name].pop("possible_output", None)
    outputs = {}
    for name, spec in declared.items():
        bound = semantics.bound_port(spec, bindings)
        encoding = (semantics.current().context.encoding(bound["type"]) if _registered_type(bound["type"])
                    else bound.get("encoding", "json"))
        if interface:
            original = next(p for p in interface["outputs"] if p["name"] == name)
            encoding = "json" if step.get("map") else semantics.current().context.encoding(original["type"])
        outputs[name] = dict(bound, encoding=encoding)
    return outputs


def assignment_gap(manifest, state, resolved):
    outputs = manifest["outputs"]
    selected = [tuple(state["bindings"][f"$goal/{i}"]) for i in range(len(outputs))]
    candidates = {}
    for i, spec in enumerate(outputs):
        required = port(spec)
        options = [s for s in selected if matches(resolved[s], required)]
        named = [s for s in options if s[1] == required.get("name")]
        candidates[str(i)] = named or options
    try:
        assignment = unique_assignment(candidates)
    except PlanError as error:
        return {"kind": error.kind, "detail": str(error)}
    if any(assignment[str(i)] != s for i, s in enumerate(selected)):
        return {
            "kind": "interface_mismatch",
            "detail": "Named project outputs require the matching source ports",
        }
    return None


def named_outputs(manifest, bindings):
    return sum(
        port(spec).get("name") == bindings[f"$goal/{i}"][1]
        for i, spec in enumerate(manifest["outputs"])
    )


def resource_gap(manifest, bindings, resolved):
    # Two project aliases may designate the same physical item. Evaluate ownership after
    # object variables have been bound along the whole route, including derived outputs.
    used = {}
    for destination, binding in bindings.items():
        supplier = tuple(binding)
        offered = resolved[supplier]
        identity = offered.get("subject", {})
        object_id = identity.get("instance") or identity.get("resource")
        if object_id:
            key = ("object", object_id)
        elif supplier[0] == "material":
            key = ("material", manifest["materials"][supplier[1]]["blob_ref"])
        else:
            key = supplier
        linear = offered.get("resource", "information") != "information"
        if key in used and (linear or used[key]):
            return {
                "kind": "interface_mismatch",
                "detail": f"{destination} reuses a consumed or exclusive resource",
            }
        used[key] = linear
    return None


def resolve_route(manifest, state):
    """Expand just one requirement. Return complete leaves, alternatives or a specific gap."""
    if not state["needs"]:
        dependencies = {s: set() for s in state["calls"]}
        for key, value in state["bindings"].items():
            consumer = key.rsplit("/", 1)[0]
            if consumer in dependencies and value[0] != "material":
                dependencies[consumer].add(value[0])
        try:
            order = list(TopologicalSorter(dependencies).static_order())
        except CycleError:
            return [], None, None
        resolved = {("material", k): port(v["type"]) for k, v in manifest["materials"].items()}
        effective_outputs = {}
        for step_id in order:
            step = definition(manifest, state, step_id)
            actual = {
                n: resolved[tuple(state["bindings"][step_id + "/" + n])] for n in step["inputs"]
            }
            try:
                effective_outputs[step_id] = resolve_ports(step, actual)
            except Problem as error:
                return [], None, {"kind": error.code, "detail": str(error)}
            resolved.update({(step_id, n): v for n, v in effective_outputs[step_id].items()})
        gap = resource_gap(manifest, state["bindings"], resolved) or assignment_gap(
            manifest, state, resolved
        )
        if gap:
            return [], None, gap
        domains = {}
        constraints = list(manifest.get("constraints", []))
        for name in order:
            step = definition(manifest, state, name)
            domains.update({f"{name}.{key}": d for key, d in step.get("parameters", {}).items()})
            for rule in step.get("constraints", []):
                terms = {f"{name}.{key}": v for key, v in rule["terms"].items()}
                constraints.append(dict(rule, terms=terms))
        return (
            [],
            {
                "order": order,
                "calls": state["calls"],
                "output_ports": effective_outputs,
                "bindings": state["bindings"],
                "domains": domains,
                "constraints": constraints,
                "selected": {},
                "offset": 0,
            },
            None,
        )
    consumer, name, required = state["needs"][0]
    choices, rejected = [], []
    for supplier, offered in offers(manifest):
        reason = supply_mismatch(offered, required)
        if reason is None:
            choices.append(supplier)
        elif port(offered)["type"] == port(required)["type"]:
            rejected.append({"source": supplier, "detail": reason})
    if not choices:
        return (
            [],
            None,
            {
                "kind": "interface_mismatch" if rejected else "missing_capability",
                "consumer": consumer,
                "port": name,
                "required": required,
                "detail": rejected[0]["detail"] if rejected else "Supply a producer or material for this input",
                **({"rejections": rejected} if rejected else {}),
            },
        )
    alternatives = []
    ancestors = _ancestor_definitions(consumer, state)
    selected_outputs = [v for k, v in state["bindings"].items() if k.startswith("$goal/")]
    for recipe, output in choices:
        if recipe in ancestors:
            continue
        calls = state["calls"]
        existing = [node for node, identifier in calls.items() if identifier == recipe]
        fresh = recipe if not existing else f"{recipe}~{len(existing) + 1}"
        instances = [fresh, *existing]
        if existing and not any([node, output] in state["bindings"].values() for node in existing):
            # A second output of an existing call can supply this requirement.
            # Keep a separate call as a candidate when object/parameter bindings can differ.
            if not manifest["steps"][recipe]["inputs"] and not manifest["steps"][recipe].get("parameters"):
                instances = existing
        for instance in instances:
            supplier = [instance, output]
            if consumer == "$goal" and supplier in selected_outputs:
                continue
            needs = list(state["needs"][1:])
            bound_calls = calls
            if recipe != "material" and instance == fresh:
                step = manifest["steps"][recipe]
                bound_calls = {**calls, instance: recipe}
                output_subject = port(step["outputs"][output]).get("subject", {})
                target_subject = port(required).get("subject", {})
                for input_name, spec in step["inputs"].items():
                    if ("instance" in target_subject and "bind" in output_subject
                            and port(spec).get("subject", {}).get("bind") == output_subject["bind"]):
                        spec = dict(port(spec), subject={**port(spec)["subject"], **target_subject})
                    needs.append([instance, input_name, spec])
            bindings = {**state["bindings"], f"{consumer}/{name}": supplier}
            alternatives.append({"needs": needs, "calls": bound_calls, "bindings": bindings})
    return alternatives, None, None


def linear_witness(domains, fixed, constraints, timeout_ms):
    """A satisfiability witness for the declared fragment. Never round a rational solution."""
    import cvc5
    from cvc5 import Kind

    solver = cvc5.Solver()
    solver.setLogic("QF_LIRA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(max(1, timeout_ms)))
    terms = {}

    def real(value):
        return solver.mkReal(str(Fraction(str(value))))

    for name, domain in domains.items():
        if name in fixed:
            continue
        sort = solver.getIntegerSort() if domain["kind"] == "integer" else solver.getRealSort()
        term = terms[name] = solver.mkConst(sort, name)
        solver.assertFormula(solver.mkTerm(Kind.GEQ, term, real(domain["min"])))
        solver.assertFormula(solver.mkTerm(Kind.LEQ, term, real(domain["max"])))
    comparisons = {"<": Kind.LT, "<=": Kind.LEQ, "==": Kind.EQUAL, ">=": Kind.GEQ, ">": Kind.GT}
    for rule in constraints:
        constant = Fraction()
        parts = []
        for key, coefficient in rule["terms"].items():
            if key not in domains:
                return "infeasible", {}
            if key in fixed:
                constant += Fraction(str(coefficient)) * Fraction(str(fixed[key]))
            else:
                parts.append(solver.mkTerm(Kind.MULT, real(coefficient), terms[key]))
        lhs = real(constant)
        for part in parts:
            lhs = solver.mkTerm(Kind.ADD, lhs, part)
        solver.assertFormula(solver.mkTerm(comparisons[rule["op"]], lhs, real(rule["rhs"])))
    answer = solver.checkSat()
    if answer.isUnknown():
        return "unknown", {}
    if answer.isUnsat():
        return "infeasible", {}
    values = dict(fixed)
    for key, term in terms.items():
        value = solver.getValue(term)
        values[key] = (
            value.getIntegerValue() if value.isIntegerValue() else str(value.getRealValue())
        )
    return "feasible", values


def parameter_choice(manifest, state, timeout_ms):
    domains, chosen = state["domains"], state["selected"]
    # Enumerate finite choices lazily. The frontier holds one offset regardless of domain size.
    for key, domain in domains.items():
        if key in chosen or "choices" not in domain:
            continue
        idx = state["offset"]
        alternatives = []
        if idx + 1 < len(domain["choices"]):
            alternatives.append(dict(state, offset=idx + 1))
        alternatives.append(dict(state, selected={**chosen, key: domain["choices"][idx]}, offset=0))
        return alternatives, None, False
    if len(domains) == len(chosen):
        for rule in state["constraints"]:
            if not rule["terms"].keys() <= chosen.keys():
                return [], None, False
            value = sum(
                Fraction(str(x)) * Fraction(str(chosen[k])) for k, x in rule["terms"].items()
            )
            if not OPS[rule["op"]](value, Fraction(str(rule["rhs"]))):
                return [], None, False
        values = chosen
    else:
        result, values = linear_witness(domains, chosen, state["constraints"], timeout_ms)
        if result != "feasible":
            return [], None, result == "unknown"
    params = {node: {} for node in state["order"]}
    cost = sum(Fraction(str(definition(manifest, state, s).get("cost", 0))) for s in params)
    for key, value in values.items():
        step, name = key.rsplit(".", 1)
        params[step][name] = value
        domain = domains[key]
        if "costs" in domain:
            cost += Fraction(str(domain["costs"][domain["choices"].index(value)]))
    candidate = {k: state[k] for k in ("calls", "order", "bindings", "output_ports")}
    candidate.update(parameters=params, cost=str(cost))
    # All candidate scores count each required claim once.
    direct = set()
    for i, output in enumerate(manifest["outputs"]):
        supplier, _ = state["bindings"][f"$goal/{i}"]
        step = definition(manifest, state, supplier) if supplier != "material" else {}
        sources = {step.get("source_ref"), *step.get("modules", {}).values()}
        name = port(output).get("name", port(output)["type"])
        for check in manifest["checks"]:
            if check["output"] == name and check.get("predicate") in step.get("claims", []):
                direct.add(check["id"])
            if (
                check["output"] == name
                and check.get("source_ref")
                and check["source_ref"] not in sources
                and (check.get("reference_ref") or check.get("holdout_refs"))
            ):
                direct.add(check["id"])
    candidate["anticipated_claims"] = sorted(direct)
    candidate["route_ref"] = digest(candidate)
    return [], candidate, len(chosen) != len(domains)


def validate_domains(step):
    for name, domain in step.get("parameters", {}).items():
        if "costs" in domain and len(domain["costs"]) != len(domain["choices"]):
            raise Problem("invalid_request", f"{step['id']}.{name}: each choice needs one cost")
        if "kind" in domain and Fraction(str(domain["min"])) > Fraction(str(domain["max"])):
            raise Problem("invalid_request", f"{step['id']}.{name}: reversed parameter bounds")
    for rule in step.get("constraints", []):
        if not rule["terms"].keys() <= step.get("parameters", {}).keys():
            raise Problem(
                "invalid_request", f"{step['id']}: constraint names an undeclared parameter"
            )
