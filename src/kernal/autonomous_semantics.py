"""MMT operationalization, explicit rule obligations, and target evaluation."""

import base64
import hashlib
from copy import deepcopy

from . import native_math as math
from .composition import (
    check,
    conjunction,
    instantiate,
    render,
    substitute,
    translated,
)
from .semantic_session import digest
from .state import ResearchError


def property_term(session, app, names, parameters):
    args = [
        parameters[a] if a in parameters and parameters[a] is not None else a
        for a in app["arguments"]
    ]
    if any(a is None for a in args):
        raise ResearchError("unresolved property parameter")
    result = session.rpc(
        "goal.apply",
        {
            "ref": app["ref"],
            "arguments": args,
            "context": [{"name": n, "type": "Int"} for n in names],
        },
    )
    session.used_paths = getattr(session, "used_paths", set()) | set(
        result.get("source_paths", [])
    )
    return instantiate(result, names)


def _occurs(term, name):
    if isinstance(term, str):
        return term == name
    return any(_occurs(child, name) for child in term[1:])


def _parameter_constraints(session, facts, parameters, unresolved, runtime_names, record):
    # Some v5 facts enter QF-LIA only after an earlier one-parameter equation
    # fixes a coefficient. Keep those equations in the final joint query.
    bindings = dict(parameters)
    constraints = []
    pending = facts
    while pending:
        deferred = []
        for app in pending:
            context = [*unresolved, *runtime_names] if app.get("derived") else unresolved
            try:
                term = property_term(session, app, context, bindings)
            except ResearchError as exc:
                if len({a for a in app["arguments"] if a in unresolved and bindings[a] is None}) < 2:
                    raise
                deferred.append((app, exc))
                continue
            if not any(_occurs(term, name) for name in runtime_names):
                constraints.append((app, term))
        if not deferred:
            break
        fixed = {}
        undecided = set()
        for app, term in constraints:
            term = substitute(term, {k: v for k, v in bindings.items() if v is not None})
            unknowns = [name for name in unresolved if _occurs(term, name)]
            if len(unknowns) != 1:
                continue
            name, = unknowns
            solved = math.solve_integer_constraints(translated(term, [name]), session.remaining())
            status = solved["solution_status"]
            record.setdefault("method_results", []).append({
                **solved, "role": "parameter_equation", "property_ref": app["ref"], "result": status,
            })
            if status == "unique":
                fixed[name] = solved["model"][name]
            else:
                undecided.add(status)
        if not fixed:
            if "timeout" in undecided:
                return constraints, "parameter_constraints_budget_exhausted"
            if "unknown" in undecided:
                return constraints, "parameter_constraints_unknown"
            if "unsat" in undecided:
                return constraints, "parameter_constraints_unsatisfiable"
            raise deferred[0][1]
        bindings.update(fixed)
        pending = [app for app, _ in deferred]
    return constraints, None


def operationalize(session, spec, record, raw=None):
    raw = raw or spec["input"]
    names, output = raw["inputs"], raw.get("output", "result")
    parameters = deepcopy(raw.get("parameters", {}))
    discovered = session.rpc("goal.rules", {})
    record["diagnostics"].extend(discovered["diagnostics"])
    rules = discovered["rules"]
    facts = list(raw.get("facts", []))
    equations = []
    unresolved = [key for key, value in parameters.items() if value is None]
    required_unique = raw.get("require_unique_parameters", unresolved)
    rule_diagnostics = []
    rule_check_statuses = set()

    # A rule may suggest an equation only when the original goal entails it.
    # Every endpoint has the conclusion's positional signature. Display names
    # of author binders are never used to infer role identity.
    for app in raw["properties"]:
        for rule in rules:
            if app["ref"] not in rule["conclusion"]:
                continue
            for uri in rule["parameter_equation"]:
                suggestion = {"ref": uri, "arguments": app["arguments"]}
                try:
                    variables = [*names, output, *unresolved]
                    equation = property_term(session, suggestion, variables, parameters)
                    required = property_term(session, app, variables, parameters)
                    domain = conjunction(
                        *(
                            property_term(session, d, variables, parameters)
                            for d in raw.get("domain", [])
                        )
                    )
                    implies = check(
                        conjunction(domain, required, ["not", equation]),
                        variables,
                        session.remaining(),
                        record,
                        "parameter_rule_coverage",
                    )
                    if implies["result"] == "unsat":
                        facts.append({**suggestion, "derived": True})
                    else:
                        rule_check_statuses.add(math.solver_status(implies))
                        rule_diagnostics.append(
                            {
                                "rule_ref": rule["ref"],
                                "assessment": "unknown",
                                "reason": "parameter equation is not established by the goal",
                            }
                        )
                except ResearchError as exc:
                    rule_diagnostics.append(
                        {
                            "rule_ref": rule["ref"],
                            "assessment": "unsupported",
                            "reason": str(exc),
                        }
                    )
    parameter_solution = None
    explicit_constraints = []
    open_binding = {
        "missing_parameters": unresolved, "equations": equations,
        "rule_diagnostics": rule_diagnostics,
    }
    if unresolved:
        explicit_constraints, failure = _parameter_constraints(
            session, facts, parameters, unresolved, [*names, output], record,
        )
        if failure:
            return {**open_binding, "reason": failure}
    if unresolved and not explicit_constraints and required_unique:
        if "timeout" in rule_check_statuses:
            reason = "parameter_constraints_budget_exhausted"
        elif "unknown" in rule_check_statuses:
            reason = "parameter_constraints_unknown"
        else:
            reason = "parameter_not_uniquely_established" if facts else "needs_user_fact"
        return {**open_binding, "reason": reason}
    if unresolved:
        joint = translated(
            conjunction(*(expression for _, expression in explicit_constraints)),
            unresolved,
        )
        solved = math.solve_integer_constraints(joint, session.remaining(), required_unique)
        status = solved["solution_status"]
        projection = solved["projection_status"]
        role = (
            "parameter_equation"
            if len(unresolved) == 1 and len(explicit_constraints) == 1
            else "joint_parameter_constraints"
        )
        detail = {
            **solved,
            "role": role,
            "property_refs": [app["ref"] for app, _ in explicit_constraints],
        }
        if role == "parameter_equation":
            detail["result"] = "empty" if status == "unsat" else status
            detail["property_ref"] = explicit_constraints[0][0]["ref"]
            if status == "unique":
                detail["values"] = [solved["model"][unresolved[0]]]
        record.setdefault("method_results", []).append(detail)
        equations.append(detail)
        if status == "unsat":
            return {**open_binding, "reason": "parameter_constraints_unsatisfiable"}
        if "timeout" in (status, projection):
            return {**open_binding, "reason": "parameter_constraints_budget_exhausted"}
        if "unknown" in (status, projection):
            return {**open_binding, "reason": "parameter_constraints_unknown"}
        parameter_solution = {
            "status": status,
            "model": solved["model"],
            "alternative_model": solved.get("alternative_model"),
            "require_unique_parameters": required_unique,
            "projection_status": projection,
            "property_refs": detail["property_refs"],
            "basis_type": "method_support",
        }
        parameters.update(solved["model"])
    for app in facts:
        variables = [*names, output] if app.get("derived") else []
        expression = property_term(session, app, variables, parameters)
        res = check(
            ["not", expression],
            variables,
            session.remaining(),
            record,
            "parameter_fact",
        )
        status = math.solver_status(res)
        if status != "unsat":
            reason = {
                "sat": "inconsistent_facts",
                "unknown": "parameter_constraints_unknown",
                "timeout": "parameter_constraints_budget_exhausted",
            }[status]
            return {**open_binding, "reason": reason}
    if parameter_solution and parameter_solution["projection_status"] == "multiple":
        return {
            **open_binding,
            "missing_parameters": required_unique,
            "parameter_solution": parameter_solution,
            "reason": "parameter_not_uniquely_established",
        }
    domain = conjunction(
        *(property_term(session, a, names, parameters) for a in raw.get("domain", []))
    )
    full_names = [*names, output]
    original_clauses = [
        property_term(session, a, full_names, parameters) for a in raw["properties"]
    ]
    root_post = substitute(conjunction(*original_clauses), {output: "answer"})
    refinements, clauses, guards = list(rule_diagnostics), [], []
    for app, original in zip(raw["properties"], original_clauses):
        chosen = original
        for rule in rules:
            if app["ref"] not in rule["conclusion"]:
                continue
            try:
                session.used_paths = getattr(session, "used_paths", set()) | set(
                    rule.get("source_paths", [])
                )
                for uri in rule["guard"]:
                    guard = property_term(
                        session,
                        {"ref": uri, "arguments": app["arguments"]},
                        full_names,
                        parameters,
                    )
                    guards.append(substitute(guard, {output: "answer"}))
                if not rule["premise"]:
                    continue
                derived = [
                    property_term(
                        session,
                        {"ref": uri, "arguments": app["arguments"]},
                        full_names,
                        parameters,
                    )
                    for uri in rule["premise"]
                ]
                premise = substitute(conjunction(*derived), {output: "answer"})
                conclusion = substitute(original, {output: "answer"})
                conditions = [
                    property_term(
                        session,
                        {"ref": uri, "arguments": app["arguments"]},
                        full_names,
                        parameters,
                    )
                    for uri in rule["condition"]
                ]
                condition = substitute(conjunction(*conditions), {output: "answer"})
                checks = [
                    check(
                        conjunction(domain, x, ["not", y]),
                        [*names, "answer"],
                        session.remaining(),
                        record,
                        "refinement_" + role,
                    )["result"]
                    for x, y, role in (
                        (conjunction(condition, premise), conclusion, "coverage"),
                        (
                            conclusion,
                            conjunction(condition, premise),
                            "non_augmentation",
                        ),
                    )
                ]
                established = checks == ["unsat", "unsat"]
                refinements.append(
                    {
                        "rule_ref": rule["ref"],
                        "assessment": "established" if established else "unknown",
                        "premise": render(premise),
                        "conclusion": render(conclusion),
                        "condition": render(condition),
                        "premise_refs": rule["premise"],
                        "conclusion_ref": app["ref"],
                    }
                )
                if established:
                    chosen = conjunction(*conditions, *derived)
                    break
            except ResearchError as exc:
                refinements.append(
                    {
                        "rule_ref": rule["ref"],
                        "assessment": "unsupported",
                        "reason": str(exc),
                    }
                )
        clauses.append(chosen)
    post = substitute(conjunction(*clauses), {output: "answer"})
    target = {
        "names": names,
        "domain": domain,
        "post": post,
        "root_post": root_post,
        "parameters": parameters,
        "name": raw.get("name", "result_function"),
        "signature": digest(
            {
                "inputs": len(names),
                "properties": [
                    {
                        **a,
                        "arguments": [
                            x
                            if x in parameters
                            else "$input" + str(names.index(x))
                            if x in names
                            else "$output"
                            if x == output
                            else x
                            for x in a["arguments"]
                        ],
                    }
                    for a in raw["properties"]
                ],
            }
        ),
        "equations": equations,
        "parameter_solution": parameter_solution,
        "refinements": refinements,
        "guard_candidates": guards,
        "property_refs": [a["ref"] for a in raw["properties"]],
    }
    nonempty = check(domain, names, session.remaining(), record, "goal_domain")
    possible = check(
        conjunction(domain, post),
        [*names, "answer"],
        session.remaining(),
        record,
        "goal_consistency",
    )
    target["domain_status"] = nonempty["result"]
    target["obligations"] = {
        "coverage": "established",
        "non_augmentation": "established",
        "consistency": "established"
        if nonempty["result"] == possible["result"] == "sat"
        else "unknown",
    }
    if any(spec["goal"].get(k) for k in ("constraints", "preferences", "restrictions")):
        target["obligations"]["coverage"] = "unknown"
    ps = translated("true", names)["parameters"]
    target["mmt_domain"] = math.expression_to_mmt(render(domain), ps)
    target["mmt_postcondition"] = math.expression_to_mmt(
        render(root_post),
        [*ps, {"name": "answer", "smt_name": "answer", "sort": "Int"}],
    )
    target["source_paths"] = sorted(getattr(session, "used_paths", set()))
    record["goal_semantics"] = {
        "domain": target["mmt_domain"],
        "postcondition": target["mmt_postcondition"],
    }
    return target


def prepare_provider(session, provider, record):
    q = provider["query"]
    theory = q["theory"]
    session.rpc("document.check", {"document_uri": theory})
    pre = session.translate(theory, ref=q["precondition_ref"])
    post = session.translate(theory, ref=q["postcondition_ref"])
    body = (
        session.translate(theory, term=provider["candidate"]["mmt_lambda"])
        if provider.get("candidate")
        else session.translate(theory, ref=q["function_ref"])
    )
    if (
        body["sort"] != "Int"
        or pre["sort"] != "Bool"
        or post["sort"] != "Bool"
        or len(post["parameters"]) != len(body["parameters"]) + 1
        or len(pre["parameters"]) != len(body["parameters"])
    ):
        raise ResearchError("invalid provider contract")
    if provider.get("candidate"):
        c = provider["candidate"]
        rt = math.source_to_mmt(c["source"], c["name"], c["parameters"])
        if not session.rpc(
            "document.parse",
            {"theory": theory, "term": body["expanded_term"], "compare_term": rt},
        ).get("alpha_equivalent"):
            raise ResearchError("provider source does not match MMT definition")
    conditions = []
    for uri in [*q.get("assumptions", []), *q.get("conditions", [])]:
        conditions.append(session.translate(theory, ref=uri))
    for condition in provider.get("inherited_conditions", []):
        if not condition.get("term"):
            raise ResearchError("uninterpreted inherited condition")
        conditions.append(session.translate(theory, term=condition["term"]))
    names = ["s" + str(i) for i in range(len(body["parameters"]))]
    domain = conjunction(
        instantiate(pre, names), *(instantiate(c, names) for c in conditions)
    )
    d = check(domain, names, session.remaining(), record, "provider_domain")
    v = check(
        conjunction(
            domain, ["not", instantiate(post, [*names, instantiate(body, names)])]
        ),
        names,
        session.remaining(),
        record,
        "provider_contract",
    )
    if d["result"] != "sat" or v["result"] != "unsat":
        return None, "unknown" if "unknown" in (d["result"], v["result"]) else "refuted"
    return {
        "key": digest(provider),
        "arity": len(names),
        "pre": pre,
        "post": post,
        "body": body,
        "conditions": conditions,
        "source": deepcopy(provider),
        "theory": theory,
    }, "supported"


def final_candidate(session, body, target, record, files):
    from .composition import executable

    body = executable(body)
    ps = [{"name": n, "smt_name": n, "sort": "Int"} for n in target["names"]]
    source = math.function_source(render(body), ps, target["name"])
    term = math.expression_to_mmt(render(body), ps)
    rt = math.source_to_mmt(source, target["name"], ps)
    theory = "http://noema.local/arith?Ints_Core"
    if not session.rpc(
        "document.parse", {"theory": theory, "term": term, "compare_term": rt}
    ).get("alpha_equivalent"):
        raise ResearchError("final Python/MMT correspondence failed")
    tr = session.translate(theory, term=rt)
    verdict = check(
        conjunction(
            target["domain"],
            [
                "not",
                substitute(
                    target.get("root_post", target["post"]),
                    {"answer": instantiate(tr, target["names"])},
                ),
            ],
        ),
        target["names"],
        session.remaining(),
        record,
        "final_source",
    )
    if verdict["result"] != "unsat":
        return None
    # A generated native archive makes the new result consumable by the existing
    # stage-four adopter as well as by autonomous research. No JSON formula DSL.
    identity = digest(
        {
            "domain": target["mmt_domain"],
            "post": target["mmt_postcondition"],
            "body": term,
        }
    )
    namespace = "http://noema.local/derived/" + identity
    archive = "Noema/result-" + identity
    theory_ref = namespace + "?Result"
    signature = " ⟶ ".join(["Int"] * len(ps))
    source_mmt = (
        f"namespace {namespace}❚\nimport core http://noema.local/arith❚\n"
        "theory Result : http://cds.omdoc.org/urtheories?LF =\n include core?Ints_Core ❙\n"
        f" domain : {signature} ⟶ Bool ❘ = {target['mmt_domain']} ❙\n"
        f" required : {signature} ⟶ Int ⟶ Bool ❘ = {target['mmt_postcondition']} ❙\n"
        f" body : {signature} ⟶ Int ❘ = {term} ❙\n❚\n"
    )
    additions = []
    for path, text in (
        (
            "META-INF/MANIFEST.MF",
            f"id: {archive}\ncontent-base: {namespace}\ndependencies: Noema/core,MMT/urtheories\n",
        ),
        ("source/result.mmt", source_mmt),
    ):
        raw = text.encode("utf-8")
        additions.append(
            {
                "archive": archive,
                "path": path,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes_base64": base64.b64encode(raw).decode("ascii"),
            }
        )
    from .semantic_session import merge_files

    captured = merge_files(files, additions)
    query = {
        "operation": "check",
        "theory": theory_ref,
        "function_ref": theory_ref + "?body",
        "precondition_ref": theory_ref + "?domain",
        "postcondition_ref": theory_ref + "?required",
    }
    record["generated_files"] = additions
    return {
        "role": "python_function",
        "source": source,
        "name": target["name"],
        "parameters": ps,
        "mmt_lambda": term,
        "source_identity": digest(source),
        "autonomous_contract": {"target": deepcopy(target), "files": captured},
        "adoption_contract": {
            "query": query,
            "files": captured,
            "inherited_conditions": [],
        },
        "basis_type": "method_support",
    }
