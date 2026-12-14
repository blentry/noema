"""Questions and activities are requirements, not extra kinds of components."""

from copy import deepcopy
import json
import re

from pyoxigraph import Literal, NamedNode, Quad

from . import claim_proofs, context, material_values
from .knowledge import Facts, n, read_port
from .rdf import RDF


def _read(facts, node, name):
    terms = facts.values(node, n(name))
    if not terms:
        return []
    (term,) = terms
    if not isinstance(term, Literal) or term.datatype.value != RDF + "JSON":
        raise ValueError(f"Expected RDF JSON for {name}")
    value = json.loads(term.value)
    if not isinstance(value, list):
        raise ValueError(f"Expected a list for {name}")
    return value


def argument_port(argument):
    return argument["port"] if isinstance(argument, dict) else argument


def argument_pointer(argument):
    return argument["pointer"] if isinstance(argument, dict) else ""


def _pointer(value):
    if not isinstance(value, str) or (value and not value.startswith("/")) or re.search(r"~(?![01])", value):
        raise ValueError("Invalid assertion pointer")


def _validate(items, kind):
    if not isinstance(items, list):
        raise ValueError(f"Expected a list of {kind}")
    required = {"component"} if kind == "activities" else {"relation", "scope", "arguments"}
    optional = {
        "activities": {"name", "graph", "arguments"},
        "decide": {"expect"},
        "premises": {"expect"},
        "assertions": {"output", "pointer", "premises"},
    }[kind]
    if kind == "assertions":
        required.add("output")
    for item in items:
        if not isinstance(item, dict) or not required <= item.keys() <= required | optional:
            raise ValueError(f"Invalid {kind} declaration: {item}")
        for field in item.keys() & {"relation", "scope", "component", "graph", "name"}:
            NamedNode(item[field])
        args = item.get("arguments", {})
        if not isinstance(args, dict):
            raise ValueError(f"Invalid {kind} arguments")
        for name, arg in args.items():
            if kind == "assertions" and isinstance(arg, dict):
                if arg.keys() != {"port", "pointer"}:
                    raise ValueError("Expected a port and pointer")
                _pointer(argument_pointer(arg))
                arg = argument_port(arg)
            if any(not isinstance(s, str) or not s.strip() for s in (name, arg)):
                raise ValueError(f"Invalid {kind} arguments")
            if kind in ("decide", "activities"):
                NamedNode(arg)
        if "expect" in item and item["expect"] not in ("pass", "fail"):
            raise ValueError("Expected pass or fail")
    if kind == "activities":
        names = [a["name"] for a in items if "name" in a]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate activity name")
    return items


def encode(node, decide, activities):
    for name, items in [("decide", decide), ("activities", activities)]:
        if items:
            node[name] = context.literal(_validate(items, name))


def answers(facts, node):
    return _validate(_read(facts, node, "decide"), "decide")


def activities(facts, node):
    return _validate(_read(facts, node, "activities"), "activities")


def validate_assertions(items, input_names, output_names):
    for item in _validate(items, "assertions"):
        args = {argument_port(a) for a in item["arguments"].values()}
        if not args <= input_names | output_names or item["output"] not in output_names:
            raise ValueError("Assertion refers to an undeclared port")
        if args & input_names & output_names or item["output"] in args:
            raise ValueError(
                "Assertion arguments must be unambiguous and distinct from the verdict"
            )
        _pointer(item.get("pointer", ""))
        for premise in _validate(item.get("premises", []), "premises"):
            if not set(premise["arguments"].values()) <= input_names:
                raise ValueError("Premise refers to an undeclared input")


def assertions(facts, component):
    items = _read(facts, component, "assertions")
    if items:

        def ports(direction):
            return {
                read_port(facts, p)[1].name for p in facts.values(component, n(direction + "Port"))
            }

        validate_assertions(items, ports("input"), ports("output"))
    return items


def decision(value, pointer=""):
    item = material_values.at(value, pointer)
    if not isinstance(item, dict) or item.get("verdict") not in (
        "pass",
        "fail",
        "unknown",
        "conflict",
    ):
        raise ValueError("Invalid decision verdict")
    conditions, questions = item.get("conditions", []), item.get("questions", [])
    if not isinstance(conditions, list) or any(
        not isinstance(v, str) or not v.strip() for v in conditions
    ):
        raise ValueError("Invalid decision conditions")
    if not isinstance(questions, list) or any(not isinstance(v, (str, dict)) for v in questions):
        raise ValueError("Invalid decision questions")
    for request in questions:
        if isinstance(request, dict) and "concept" in request:
            NamedNode(request["concept"])
        if isinstance(request, dict) and request.keys() & {"condition", "branches", "given"}:
            if item["verdict"] != "unknown":
                raise ValueError("A sufficient condition requires an unresolved decision")
            _condition(request)
    return item


def _condition(request):
    condition = request.get("condition")
    _validate([condition], "decide")
    given = request.get("given", {})
    branches = request.get("branches")
    if (
        "expect" in condition
        or not isinstance(given, dict)
        or not given.keys() <= set(condition["arguments"].values())
        or any(v is None for v in given.values())
        or not isinstance(branches, dict)
        or not branches
        or not branches.keys() <= {"pass", "fail"}
    ):
        raise ValueError("Invalid condition bindings or branches")
    for branch in branches.values():
        if (
            not isinstance(branch, dict)
            or branch.keys() != {"verdict", "basis"}
            or branch["verdict"] not in ("pass", "fail")
            or not isinstance(branch["basis"], str)
            or not branch["basis"].strip()
        ):
            raise ValueError("A condition branch requires a verdict and its basis")
    return condition


def _condition_support(request, answer):
    condition = _condition(request)
    if any(answer.get(key) != value for key, value in condition.items()):
        return
    given = request.get("given", {})
    if "observation" in answer:
        observed = answer["observation"]
        if context.digest(answer.get("given", {})) != context.digest(given):
            return
        fields = ("question", "source", "respondent", "basis")
        limits = observed.get("conditions")
        if (observed.get("role") not in ("author", "ai") or observed.get("verdict") not in ("pass", "fail")
                or any(not isinstance(observed.get(k), str) or not observed[k].strip() for k in fields)
                or not isinstance(limits, list)
                or any(not isinstance(c, str) or not c.strip() for c in limits)):
            raise ValueError("A condition observation needs attributed evidence")
        conditions = set(limits)
        if observed["role"] == "ai":
            conditions.add(observed["question"])
        return observed["verdict"], conditions
    identity = answer.get("identity", {})
    args = identity.get("arguments", {})
    if (answer.get("verdict") not in ("pass", "fail", "conditional")
            or answer.get("proposition") != "urn:noema:proposition:" + context.digest(identity)
            or any(identity.get(k) != condition[k] for k in ("relation", "scope"))
            or args.keys() != condition["arguments"].keys()
            or any(not args[name] or key in given and args[name] != context.digest(given[key])
                   for name, key in condition["arguments"].items())):
        return
    direction = answer.get("direction")
    if answer["verdict"] != "conditional" and direction != answer["verdict"]:
        return
    if not any(p.get("usable") and p.get("checks") and p.get("event")
               and p["verdict"] == direction for p in answer.get("evidence", ())):
        return
    return direction, set(answer.get("conditions", ()))


def resolve_conditions(decisions, answers):
    """Combine rechecked answers with the exact implications tested by the issuing method."""
    result = deepcopy(decisions)
    for item in result:
        derived = []
        for proof in item["evidence"]:
            if (not proof.get("usable") or proof["verdict"] != "unknown"
                    or not proof.get("event") or not proof.get("checks")):
                continue
            for request in proof["questions"]:
                if not isinstance(request, dict) or "condition" not in request:
                    continue
                for answer in answers:
                    support = _condition_support(request, answer)
                    if not support:
                        continue
                    direction, limits = support
                    # Absence of a converse proves nothing about the other branch.
                    if branch := request["branches"].get(direction):
                        derived.append({
                            **proof, **branch, "questions": [], "condition_answer": answer,
                            "conditions": sorted(limits | set(proof["conditions"])),
                        })
        if derived:
            item["evidence"].extend(derived)
            for key in ("direction", "conditions"):
                item.pop(key, None)
            item.update(claim_proofs.weigh(item["evidence"], conflict=bool(item.get("conflicts")),
                                          incomplete=item.get("incomplete", False)))
    return result


def matches(question, assertion):
    return (
        question["relation"] == assertion["relation"]
        and question["scope"] == assertion["scope"]
        and question["arguments"].keys() == assertion["arguments"].keys()
    )


def describes(activity, ref):
    return all(activity.get(k, ref[k]) == ref[k] for k in ("component", "graph"))


def premises(assertion, step):
    return [
        {**p, "arguments": {name: step["input_keys"][local] for name, local in p["arguments"].items()},
         "expect": p.get("expect", "pass")}
        for p in assertion.get("premises", ())
    ]


def bind(question, assertion, step):
    ports = {**step["input_keys"], **step["output_keys"]}
    arguments = {arg: ports[argument_port(local)] for arg, local in assertion["arguments"].items()}
    if arguments != question["arguments"]:
        return None
    return {
        "position": step["position"],
        "graph": step["graph"],
        "component": step["component"],
        "output": step["output_keys"][assertion["output"]],
        "pointer": assertion.get("pointer", ""),
        "argument_pointers": {name: argument_pointer(arg) for name, arg in assertion["arguments"].items()},
        "premises": premises(assertion, step),
    }


def supported(store, goal, records, inherited):
    """Reconstruct answers from checked deliveries; a prior verdict alone is not evidence."""
    from . import workflow

    prior = [[] for _ in goal.questions]
    methods, plans = {}, {}
    fixed = context.values(store, goal.graph)
    available = {**fixed, **{k: item["value"] for k, item in inherited.items()}}
    for _, item in records:
        graph = item["graph"]
        if NamedNode(graph) not in goal.adopt or item.get("nested"):
            continue
        method = graph, item["component"]
        if method not in methods:
            methods[method] = assertions(Facts(store, graph), NamedNode(item["component"]))
        if not methods[method]:
            continue
        plan = NamedNode(item["plan"])
        if plan not in plans:
            facts = Facts(store, plan)
            (selected,) = facts.values(plan, n("selectedRoute"))
            plans[plan] = json.loads(selected.value)["steps"]
        for step in plans[plan]:
            if (step["graph"], step["component"]) != method:
                continue
            for assertion in methods[method]:
                if step["output_keys"][assertion["output"]] != item["key"]:
                    continue
                try:
                    result = decision(item["value"], assertion.get("pointer", ""))
                except ValueError:
                    continue
                if result["verdict"] not in ("pass", "fail", "conflict"):
                    continue
                for index, question in enumerate(goal.questions):
                    if "review_indices" in item and index not in item["review_indices"]:
                        continue
                    if not matches(question, assertion) or not (bound := bind(question, assertion, step)):
                        continue
                    keys = set(question["arguments"].values())
                    if not keys <= available.keys():
                        continue
                    # A key can also name a different checked intermediate in a
                    # later branch. Compare the original values, not just names.
                    run = NamedNode(item["execution"])
                    (input_data,) = store.quads_for_pattern(run, n("initialData"), None, run)
                    inputs = json.loads(input_data.object.value)
                    if any(not _same_argument(store, run, key, inputs, available, inherited,
                                              bound["argument_pointers"][arg])
                           for arg, key in question["arguments"].items()):
                        continue
                    materials = {}
                    for arg, key in question["arguments"].items():
                        value = inputs.get(key, available[key])
                        materials[arg] = workflow.BLOB + (workflow._blob_value(value)
                            or workflow._digest(workflow._json(value).encode()))
                    prior[index].append(
                        {
                            **{k: item[k] for k in ("graph", "component", "execution", "artifact")},
                            "event": item["source_event"],
                            "output": item["key"],
                            "checks": item["evidence"],
                            "materials": materials,
                            "conditions": sorted(set(item["conditions"]) | set(result.get("conditions", ()))),
                            "questions": [],
                            "basis": result.get("basis"),
                            "verdict": result["verdict"],
                            "pointer": assertion.get("pointer", ""),
                            "argument_pointers": bound["argument_pointers"],
                            "premises": bound["premises"],
                            "dependencies": item["dependencies"],
                            "simulation": item["simulation"],
                            "dependency_graphs": item["dependency_graphs"],
                        }
                    )
    return prior


def _same_argument(store, run, key, inputs, available, inherited, pointer):
    if key in inputs:
        try:
            if context.digest(material_values.at(inputs[key], pointer)) != context.digest(
                material_values.at(available[key], pointer)
            ):
                return False
        except ValueError:
            return False
        if key not in inherited:
            return True
        source = inherited[key].get("source_event")
        if not source:
            return False
        journal = Facts(store, run)
        return any(
            journal.values(b, n("dataKey")) == {Literal(key)}
            and journal.values(b, n("invocation")) == {NamedNode(source)}
            for b in journal.values(run, n("inherited"))
        )
    if key not in inherited:
        return False
    # Do not transfer a result to a new experiment merely because it returned
    # the same number. The producing invocation must still be the same.
    source = inherited[key]
    return source.get("execution") == run.value and source["key"] == key


def compile_plan(goal, steps, methods, previous, conflicts, dependencies=None):
    """Bind logical arguments to concrete data positions, never just to a matching class."""
    questions, activities = [], []
    for index, question in enumerate(goal.questions):
        sources = [
            source
            for step, declarations in zip(steps, methods, strict=True)
            for item in declarations
            if matches(question, item)
            if (source := bind(question, item, step))
        ]
        sources.extend(previous[index])
        if not sources:
            raise ValueError("missing_decision_basis")
        pointers = [source["argument_pointers"] for source in sources]
        if any(pointer != pointers[0] for pointer in pointers[1:]):
            raise ValueError("ambiguous_decision_arguments")
        links = (dependencies or {}).get(index, [])
        for source in sources:
            source["needs"] = []
            for requirement in source["premises"]:
                indices = [i for i, q in enumerate(goal.questions) if matches(requirement, q)
                           and q["arguments"] == requirement["arguments"]]
                if not indices:
                    raise ValueError("missing_decision_premise")
                source["needs"].append({"index": indices[0], "expect": requirement["expect"]})
            if links and not any(s["premises"] for s in sources):
                source["needs"] = links
        affected = [c for c in conflicts if c["name"] in question["arguments"].values()]
        questions.append({"question": question, "sources": sources, "conflicts": affected,
                          "argument_pointers": pointers[0], "dependencies": links})
    # Match separate occurrences injectively. A broad request may have to give
    # up its first match to a later request with a specific input binding.
    if goal.activities:
        from .requirements import bind_activities

        activities = bind_activities(goal.activities, steps)
    return {"decisions": questions, "activities": activities,
            "requested": getattr(goal, "requested_questions", len(questions))}


def _events(program, journal):
    events = {}
    for event in journal.values(journal.root, "event"):
        if not journal.values(event, "returnedBy") or journal.values(event, "parentInvocation"):
            continue
        state = journal.one(event, "state")
        position = program.one(state, "stepPosition", False, graph=program.header)
        if position is not None:
            events[int(position.value)] = event
    return events


def _checked(source, event, journal, token):
    key = source["output"]
    if not event or key not in token.data:
        return None
    for record in journal.values(event, "returnedOutput"):
        if (
            journal.one(record, "dataKey").value != key
            or journal.one(record, "artifact").value != token.binding(key)[1]
        ):
            continue
        checks = journal.values(record, "evidence")
        if (not checks or not set(checks) <= set(journal.values(event, "checkEvidence"))
                or not all(journal.one(c, "passed", False) == Literal(True)
                           and journal.one(c, "outcome", False) == Literal("pass") for c in checks)):
            continue
        try:
            result = decision(token.data[key], source["pointer"])
        except ValueError:
            continue
        return {
            **source,
            "event": event.value,
            "execution": journal.root.value,
            "artifact": journal.one(record, "artifact").value,
            "checks": sorted(c.value for c in checks),
            "verdict": result["verdict"],
            "basis": result.get("basis"),
            "questions": result.get("questions", []),
            "conditions": sorted(
                set(result.get("conditions", []))
                | {v.value for v in journal.values(record, "condition")}
            ),
        }


def identity(entry, token):
    question = entry["question"]
    identity = {k: question[k] for k in ("relation", "scope")}
    identity["contracts"] = entry.get("contracts", {})
    pointers = entry["argument_pointers"]
    arguments, materials = {}, {}
    for name, key in question["arguments"].items():
        try:
            arguments[name] = context.digest(material_values.at(token.data[key], pointers.get(name, "")))
            materials[name] = token.binding(key)[1]
        except (ValueError, KeyError):
            arguments[name] = None
    identity["arguments"] = arguments
    return identity, materials, "urn:noema:proposition:" + context.digest(identity)


def _summarize(entry, evidence, token):
    subject, materials, proposition = identity(entry, token)
    if None in subject["arguments"].values():
        evidence = []
    for proof in evidence:
        proof.setdefault("materials", materials)
    incomplete = len(evidence) != len(entry["sources"])
    return {
        **entry["question"],
        "identity": subject,
        "proposition": proposition,
        **({"incomplete": True} if incomplete else {}),
        **claim_proofs.weigh(evidence, conflict=bool(entry["conflicts"]), incomplete=incomplete),
        "evidence": evidence,
        "conflicts": entry["conflicts"],
    }


def adjudicate(entries, token, resolve):
    """Follow actual proof alternatives, including negated and conditional premises."""
    answers = {}

    def visit(index, path, descend):
        if index in path or not 0 <= index < len(entries):
            return {"verdict": "unknown"}
        if index in answers:
            return answers[index]
        entry = entries[index]
        evidence = []
        for source in entry["sources"]:
            proof = resolve(source)
            if not proof:
                continue
            requirements = []
            for dependency in source.get("needs", ()):
                answer = descend(dependency["index"], path | {index}, descend)
                requirements.append({
                    **dependency, "proposition": answer.get("proposition"),
                    "verdict": answer["verdict"], "direction": answer.get("direction"),
                    "conditions": answer.get("conditions", []),
                    "proofs": [p["event"] for p in answer.get("evidence", ()) if p["usable"]],
                })
            evidence.append({**proof, "requirements": requirements})
        answers[index] = _summarize(entry, evidence, token)
        return answers[index]

    # Explicit recursion keeps the resolver's store out of a closure reference cycle.
    return [visit(i, set(), visit) for i in range(len(entries))]


def _derivation(required, activities, token, journal):
    from .workflow import GENERATED

    key = required["key"]
    answer = {**required, "verified": False}
    event = activities.get((required["activity"], required["position"]))
    if not event or key not in token.deps.written or key not in token.data:
        return answer
    _, artifact, origins = token.binding(key)
    answer.update(event=event.value, artifact=artifact)
    start = int(journal.one(event, "sequence").value)
    end = int(journal.one(journal.one(event, "returnedBy"), "sequence").value)
    for returned in sorted(journal.values(event, "returnedOutput"), key=str):
        material = journal.one(returned, "artifact")
        # Common code, a shared input or an equal value is insufficient. Trace the
        # generating event inside this invocation to the actual returned binding.
        for origin in sorted(journal.values(returned, "origin"), key=str):
            if (origin.value in origins and Quad(origin, GENERATED, material, journal.root) in journal.db
                    and start < int(journal.one(origin, "sequence").value) < end):
                return {**answer, "verified": True, "origin": origin.value,
                        "returned": returned.value, "source_artifact": material.value}
    return answer


def report(journal, judgment):
    record = journal.one(judgment, "decisionRecord", False) if judgment else None
    return json.loads(record.value) if record else {}


def questions(decisions):
    return [question for item in decisions if item["verdict"] not in ("pass", "fail")
            for proof in item["evidence"] if proof["usable"] for question in proof["questions"]]


def _followups(result, program):
    """Suggest new requirements, never assume a missing observation or run an action."""
    concepts = sorted(
        {q["concept"] for q in result["questions"] if isinstance(q, dict) and "concept" in q}
    )
    goal = program.one(program.header, "goalGraph", False, graph=program.header)
    if not concepts or not goal:
        return
    previous = sorted(context.positions(program.db, Facts(program.db, goal), "requires"))
    result["subgoals"] = [
        {
            "revises": goal.value,
            "inherit": True,
            "requires": [c],
            "remove": previous,
            "activities": [],
            "decide": [],
            "acceptance": [],
        }
        for c in concepts
    ]


def evaluate(program, journal, root_token, judgment, status, *, read=None):
    plan = program.one(program.header, "decisionPlan", False, graph=program.header)
    if not plan:
        return None
    requirements = json.loads(plan.value)
    events = _events(program, journal)
    result = {"decisions": [], "activities": [], "questions": []}
    accepted = status == "completed"
    activities = {}
    for item in requirements["activities"]:
        event = events.get(item["position"])
        if event:
            state = program.states[journal.one(event, "state").value]
            if not describes(item, {"component": state.component.value, "graph": state.revision.value}):
                event = None
        if event and "name" in item:
            activities[item["name"], item["position"]] = event
        result["activities"].append({**item, "event": event.value if event else None})
        if not event:
            accepted = False
    for item in requirements.get("derivations", ()):
        proof = _derivation(item, activities, root_token, journal)
        result.setdefault("derivations", []).append(proof)
        if not proof["verified"]:
            accepted = False
    from . import history
    from .governance import unavailable_graphs

    available = None

    def resolve(source):
        nonlocal available
        if "execution" not in source:
            return _checked(source, events.get(source["position"]), journal, root_token)
        if available is None:
            available = history.checked_sources(program.db, read=read, inactive=unavailable_graphs(program.db))
        return history.witness(source, available(source["execution"]).get(source["output"]))

    answers = adjudicate(requirements["decisions"], root_token, resolve)
    requested = requirements.get("requested", len(answers))
    result["decisions"] = answers[:requested]
    for answer in answers:
        journal.add(judgment, "proposition", NamedNode(answer["proposition"]))
    if len(answers) > requested:
        result["premises"] = answers[requested:]
    result["questions"] = questions(result["decisions"])
    for answer in result["decisions"]:
        if answer["verdict"] not in ("pass", "fail"):
            if accepted:
                accepted = None
        elif answer.get("expect", answer["verdict"]) != answer["verdict"]:
            accepted = False
    _followups(result, program)
    journal.add(judgment, "decisionRecord", Literal(json.dumps(result, sort_keys=True)))
    return {**result, "accepted": accepted}
