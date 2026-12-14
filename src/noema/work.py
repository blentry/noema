"""Continue a question using the same graph operations as the individual tools."""

from functools import partial
import json

from pyoxigraph import Literal, NamedNode, Quad

from . import (
    context,
    effects,
    governance,
    graph_workspace as ws,
    history,
    inquiry,
    requirements,
    studies,
)
from .contracts import GOAL_FIELDS
from .knowledge import Facts, n
from .rdf import RDF_TYPE


def _read(db, receipt):
    node = NamedNode(receipt)
    records = list(db.quads_for_pattern(node, n("workRecord"), None, node))
    if len(records) != 1 or Quad(node, ws.KIND, Literal("receipt"), ws.REGISTRY) not in db:
        raise ValueError(f"Unknown receipt: {receipt}")
    return json.loads(records[0].object.value)


def recheck(db, directory, execution):
    return history.recheck(
        db,
        execution,
        read=partial(ws.read_blob, directory),
        inactive=governance.unavailable_graphs(db),
    )


def inspect(db, directory, *, receipt=None, task=None, view="summary", current=False):
    if task:
        matches = db.quads_for_pattern(None, n("taskName"), Literal(task), None)
        entries = [
            q.subject
            for q in matches
            if q.graph_name == q.subject
            and Quad(q.subject, ws.KIND, Literal("receipt"), ws.REGISTRY) in db
        ]
        if not entries:
            raise ValueError(f"Unknown task: {task}")
        receipt = max(
            (int(q.object.value), node.value)
            for node in entries
            for q in db.quads_for_pattern(node, n("recordedAt"), None, node)
        )[1]
    work = _read(db, receipt)
    result = work[view]
    if current:
        result["recheck"] = [recheck(db, directory, run) for run in work["summary"]["executions"]]
        if work["summary"]["decisions"]:
            result["current_decisions"] = _resolve(work["records"], result["recheck"])
    return result


def _supplies(values, prior):
    if isinstance(values, dict):
        for name, value in values.items():
            concept = prior.get(name, {}).get("concept", name)
            yield {
                "concept": concept,
                "value": value,
                **({"name": name} if name != concept else {}),
            }
    else:
        yield from values


def _position(item):
    return item.get("name", item.get("concept", item.get("port")))


def _policy(db, p, base):
    if p.get("project_adoption"):
        if (
            "adopt" not in p
            or set(p["adopt"]) != set(p.get("adoption_basis", {}))
            or not all(ws.is_available(db, graph, "knowledge") for graph in p["adopt"])
        ):
            raise ValueError(
                "A project convention needs explicit available revisions and their basis"
            )
    if "adopt" in p or (base and base.get("goal")) or not p.get("decide"):
        return {}
    entries = db.quads_for_pattern(ws.REGISTRY, n("methodPolicy"), None, ws.REGISTRY)
    latest = max(
        (json.loads(q.object.value) for q in entries), key=lambda row: row["time"], default=None
    )
    if not latest:
        return {}
    return {"adopt": latest["adopt"], "adoption_basis": latest["basis"]}


def _alternatives(db, draft):
    from .catalog import Index

    if "document" not in draft:
        return []
    goal = Facts(db, draft["document"]["@id"])
    selected = {g.value for g in goal.iris(context.root(goal), n("adopt"))}
    options = []
    for question in context.read_json(goal, "decide", []):
        for graph in sorted(Index(db).relations(question["relation"]) - selected):
            facts = Facts(db, graph)
            for component in facts.rows:
                if not facts.values(component, n("assertions")):
                    continue
                for method in inquiry.assertions(facts, component):
                    if method["relation"] == question["relation"]:
                        options.append(
                            {
                                "graph": graph,
                                "component": component.value,
                                "requested": question,
                                "assertion": method,
                                "same_signature": inquiry.matches(question, method),
                            }
                        )
    return options


def explore(db, invoke, p):
    if "study" in p:
        cases = studies.expand({**p, "request": "preview"})
        return {
            "cases": [
                {**explore(db, invoke, task), "study_context": task["study_context"]}
                for task in cases
            ]
        }
    parent = _read(db, p["base"])["summary"] if "base" in p else None
    options = {key: p[key] for key in ("query", "relation", "ontology_graphs") if key in p}
    limit = p.get("limit", 12)
    requested = p.get("want", p.get("requires", []))
    wants = [w if isinstance(w, str) else w.get("concept") for w in requested]
    if p.get("output"):
        wants.append(p["output"])
    if not wants and parent and parent["goal"]:
        wants = [
            c.value
            for c, _ in context.positions(db, Facts(db, parent["goal"]), "requires").values()
        ]
    cards, previous, truncated = {}, {}, False
    for output in wants or [p.get("output")]:
        result = invoke("discover", **options, output=output, limit=limit)
        truncated |= result.get("truncated", False)
        for card in result["candidates"]:
            cards[card["graph"], card["component"]] = card
        for item in result.get("history", []):
            previous[item["execution"], item["key"]] = item
    options = {
        k: p[k]
        for k in ("search_budget", "knowledge_graphs", "ontology_graphs", "max_calls")
        if k in p
    }
    query = dict(p)
    if (
        not requested
        and not (parent and parent["goal"])
        and not (p.get("activities") or p.get("decide"))
    ):
        query["want"] = wants or sorted(
            {name for card in cards.values() for name in card["provides"]}
        )
    draft = _draft(
        db, invoke, query, parent, "urn:noema:preview:" + context.digest(p), publish=False
    )
    analysis = (
        invoke("analyze", document=draft["document"], **options) if "document" in draft else {}
    )
    questions = requirements.explain(analysis, cards, draft.get("missing_values", []))
    ranked = sorted(
        cards.values(),
        key=lambda c: (not c["applicable"], len(c["missing"]), -len(c["given_concepts"])),
    )
    return {
        "candidates": ranked[:limit],
        "history": list(previous.values())[:limit],
        "truncated": truncated or len(ranked) > limit or len(previous) > limit,
        "questions": questions,
        "coverage": analysis.get("coverage", {}),
        "semantic_check": analysis.get("semantic_check", {}),
        "uses": [c["calls"] for c in analysis.get("candidates", [])[:limit]],
    }


def _draft(db, invoke, p, base, root, *, publish=True):
    fields = {**_policy(db, p, base), **{k: p[k] for k in GOAL_FIELDS if k in p}}
    prior = {}
    if base and base["goal"]:
        fields.update(revises=base["goal"], inherit=True)
        prior = context.facts(db, base["goal"])
    elif base:
        prior = {_position(item): item for item in base.get("materials", [])}
    if "want" in p:
        if "requires" in fields:
            raise ValueError("Specify want or requires once")
        fields["requires"] = p["want"]
    fields["available"] = [
        *p.get("available", []),
        *_supplies(p.get("given", []), prior),
        *_supplies(p.get("change", []), prior),
    ]
    if base and not base["goal"]:
        replaced = {_position(item) for item in fields["available"]} | set(fields.pop("remove", []))
        fields["available"].extend(item for key, item in prior.items() if key not in replaced)
    if not any(fields.get(k) for k in ("requires", "decide", "activities", "revises")):
        return {"materials": fields["available"]}
    draft = invoke("draft-goal", goal=root, study_context=p.get("study_context"), **fields)
    if publish:
        invoke("publish", kind="goal", document=draft["document"])
    return draft


def _choose(proposal, base):
    candidates = proposal["candidates"]
    coverage = proposal.get("coverage", {})
    if coverage.get("stop") == "budget" or proposal.get("unverified"):
        return None
    if proposal.get("selection"):
        return next((c for c in candidates if c["id"] == proposal["selected"]), None)
    if len(candidates) == 1:
        return candidates[0]
    if base and candidates:
        prior = {_method(item) for item in base["methods"]}
        comparable = [c for c in candidates if all(_method(s) in prior for s in c["steps"])]
        if len(comparable) == 1:
            return comparable[0]
        if comparable:
            candidates = comparable
    # Only remove alternatives superseded on the same consumer ports. An unrelated
    # implementation with fewer steps has no preference over another method.
    if len(candidates) > 1:
        preferred = [a for a in candidates if all(a is b or _retains(a, b) for b in candidates)]
        if len(preferred) == 1:
            return preferred[0]


def _method(item):
    return tuple(
        item.get(k) for k in ("component", "graph", "implementation", "implementation_graph")
    )


def _retains(chosen, alternative):
    def bindings(candidate):
        result = {}
        for step in candidate["steps"]:
            for local, item in zip(step["input_keys"], step["inputs"], strict=True):
                key = _method(step), local
                if key in result:
                    return {}
                result[key] = item
        return result

    left, right = bindings(chosen), bindings(alternative)
    if not left or not left.keys() <= right.keys():
        return False
    preferred = False
    for key, a in left.items():
        b = right[key]
        if any(
            a.get(k) != b.get(k)
            for k in ("actual", "required", "mapping", "material", "resource_state")
        ):
            return False
        if "position" in a:
            if "position" not in b or _method(a) != _method(b) or a["output"] != b["output"]:
                return False
        elif "position" not in b:
            if any(a.get(k) != b.get(k) for k in ("data_key", "execution", "source_event")):
                return False
        elif not a.get("execution") or a.get("automatic") and _method(a) == _method(b):
            preferred = True
        else:
            return False
    return preferred


def _plan(db, invoke, records, p, base, execution, *, independent=False):
    goal = "urn:noema:goal:" + context.digest(execution)
    draft = records["draft"] = _draft(db, invoke, p, base, goal)
    if "document" not in draft:
        return [{"reason": "specify_requirement"}]
    if draft["missing_values"]:
        return [{"reason": "missing_value", "position": key} for key in draft["missing_values"]]
    options = {
        k: p[k]
        for k in ("max_calls", "search_budget", "knowledge_graphs", "ontology_graphs")
        if k in p
    }
    calls = p.get("candidate")
    if calls is None:
        proposal = records["proposal"] = invoke(
            "propose", goal=goal, search=p.get("search", "sufficient"), **options
        )
        chosen = _choose(proposal, base)
        if not chosen:
            if proposal.get("coverage", {}).get("stop") == "budget":
                return [{"reason": "search_budget_exhausted", "explored": proposal["explored"]}]
            if proposal["candidates"]:
                return [
                    {
                        "reason": "choose_basis",
                        "alternatives": [c["calls"] for c in proposal["candidates"]],
                    }
                ]
            return [
                *proposal.get("semantic_check", {}).get("mapping_opportunities", []),
                *proposal["near_matches"],
            ] or [{"reason": proposal["status"]}]
        calls = chosen["calls"]
    plan = records["plan"] = invoke("check-plan", goal=goal, candidate=calls, **options)
    if plan["status"] != "ready" or plan.get("unverified"):
        return plan["near_matches"] or [
            {"reason": "unverified", "gaps": plan.get("unverified", [])}
        ]
    return effects.questions(
        db, plan, execution, independent=independent or p.get("search") == "any"
    )


def _partial(db, invoke, records, p, issues, execution):
    """Check a narrower goal in exactly the same context, without closing the original."""
    proposal = records["proposal"]
    if (
        not proposal
        or proposal["status"] not in {"blocked", "proposed"}
        or proposal.get("unverified")
    ):
        return False
    goal = records["draft"]["document"]["@id"]
    original = Facts(db, goal)
    root = context.root(original)
    if any(
        original.values(root, n(field))
        for field in ("selection", "acceptance", "activities", "hardConstraint")
    ):
        return False
    if proposal["semantic_check"].get("incomplete") or records["draft"]["conflicts"]:
        return False
    options = {
        k: v
        for k, v in p.items()
        if k in ("max_calls", "ontology_graphs", "knowledge_graphs", "search_budget")
    }
    if "search_budget" in options:
        options["search_budget"] -= proposal["explored"]
        if options["search_budget"] <= 0:
            return False
    positions = context.positions(db, original, "requires")
    candidates = proposal["candidates"]
    part = {"decide": [], "revises": goal, "inherit": True, "goal": goal + "/partial"}
    if candidates:
        calls, boundary = requirements.common_work(candidates)
        if not boundary or boundary & context.facts(db, goal).keys():
            return False
        part.update(remove=sorted(positions), requires=sorted(boundary))
    else:
        missing = {path[0] for item in proposal["near_matches"] if (path := item.get("path"))}
        missing.update(
            item["path"][0]
            for item in proposal.get("positions", ())
            if not item["providers"] and not item["supplies"]
        )
        missing.intersection_update(positions)
        if not positions.keys() - missing or not missing and not original.values(root, n("decide")):
            return False
        part.update(remove=sorted(missing))
        calls = None
    draft = invoke("draft-goal", **part)
    invoke("publish", kind="goal", document=draft["document"])
    if calls is None:
        portion = records["partial_proposal"] = invoke("propose", goal=part["goal"], **options)
        chosen = _choose(portion, None)
        if not chosen:
            return False
        calls = chosen["calls"]
    plan = invoke("check-plan", goal=part["goal"], candidate=calls, **options)
    if plan["status"] != "ready" or plan.get("unverified") or not calls:
        return False
    if effects.questions(db, plan, execution, independent=True):
        return False
    records.update(partial={"draft": draft, "questions": issues}, plan=plan)
    return True


def _summarize(db, receipt, records, p, base):
    issues = records.get("issues", [])
    draft, proposal, plan, run = (records[k] or {} for k in ("draft", "proposal", "plan", "run"))
    decision = plan.get("candidates", [None])[0] if run else None
    work = []
    outputs, reused = {}, []
    if decision:
        for item in decision["outputs"]:
            key = item.get("mapped_key", item["data_key"])
            if key in run["data"]:
                outputs[item["goal_key"]] = run["data"][key]
        graph = Facts(db, plan["plan_graph"])
        run_node = NamedNode(run["execution"])
        positions = {
            int(position.value)
            for event in db.quads_for_pattern(run_node, n("event"), None, run_node)
            for state in db.quads_for_pattern(event.object, n("state"), None, run_node)
            for position in graph.values(state.object, n("stepPosition"))
        }
        work = [plan["submitted_calls"][i] for i in sorted(positions)]
        for binding in graph.iris(graph.graph, n("stageInput")):
            if graph.values(binding, n("fromExecution")):
                reused.append(
                    {
                        key: graph.iris(binding, n(prop))[0].value
                        for key, prop in (
                            ("execution", "fromExecution"),
                            ("key", "fromKey"),
                            ("concept", "actualConcept"),
                        )
                    }
                )
    methods = list(base["methods"]) if base else []
    for call in work:
        method = {k: v for k, v in call.items() if k not in ("inputs", "outputs")}
        if method not in methods:
            methods.append(method)
    partial = records.get("partial")
    if partial:
        issues = partial["questions"]
    status = run.get("status", "blocked")
    if partial and status == "completed":
        status = "partial"
    return {
        "receipt": receipt,
        "task": p.get("task", base["task"] if base else p["request"]),
        **({"materials": draft["materials"]} if "materials" in draft else {}),
        "requirements": {
            key: value
            for key, value in draft.get("document", {}).get("@graph", [{}])[0].items()
            if key in ("requires", "adopt", "acceptance", "requiredPort", "decide", "activities")
        },
        "base": p.get("base"),
        "goal": draft.get("document", {}).get("@id"),
        "proposals": [
            q["proposal_graph"]
            for q in (proposal, records.get("partial_proposal"))
            if q and "proposal_graph" in q
        ],
        "plans": [plan["plan_graph"]] if plan.get("status") == "ready" else [],
        "executions": [run["execution"]] if run else [],
        "coverage": proposal.get("coverage", {}),
        **({"study_context": records["study_context"]} if "study_context" in records else {}),
        "status": status,
        "accepted": None if partial else run.get("accepted"),
        "outputs": outputs,
        "work": work,
        "methods": methods,
        "reused": reused,
        "changes": draft.get("revision", {}),
        "questions": [*issues, *run.get("questions", []), *run.get("handoffs", [])],
        **{
            k: run.get(k, [])
            for k in (
                "decisions",
                "activities",
                "claim_results",
                "conditions",
                "derivations",
                "premises",
            )
        },
        **{k: run[k] for k in ("reason", "action_key", "judgment", "unverified") if k in run},
    }


_PAUSED = {"waiting", "limit", "recheck_required"}


def _requests(decisions):
    for item in decisions:
        if item["verdict"] not in ("unknown", "conditional"):
            continue
        for proof in item["evidence"]:
            if proof.get("usable") and proof.get("checks") and proof["verdict"] == "unknown":
                for question in proof.get("questions", []):
                    if isinstance(question, dict) and "condition" in question:
                        yield item, question


def _questions(receipt, decisions):
    return [
        dict(
            q,
            id="urn:noema:question:" + context.digest([receipt, item["proposition"], q]),
            proposition=item["proposition"],
        )
        for item, q in _requests(decisions)
    ]


def _follow(db, records, row, index):
    from .catalog import Index

    if (
        "design" in records
        or row.get("partial")
        or row["run"]["status"] != "completed"
        or not row["run"].get("questions")
    ):
        return
    graph = row["draft"]["document"]["@id"]
    goal = Facts(db, graph)
    adopted = {v.value for v in goal.iris(context.root(goal), n("adopt"))}
    context_keys = context.facts(db, graph)
    for item, q in _requests(row["run"].get("decisions", [])):
        condition = q["condition"]
        if not adopted.intersection(Index(db).relations(condition["relation"])):
            continue
        givens = q.get("given", {})
        if any(
            key in context_keys
            and context.digest(context_keys[key].get("value")) != context.digest(value)
            for key, value in givens.items()
        ):
            continue
        marker = context.digest([condition, givens])
        if marker in records["tasks"][index].get("ancestors", []):
            continue
        if any(
            t.get("condition_of") == index
            and t.get("condition_key") == marker
            and t.get("proposition") == item["proposition"]
            for t in records["tasks"]
        ):
            continue
        task = {
            k: v
            for k, v in records["request"].items()
            if k in ("max_calls", "knowledge_graphs", "ontology_graphs", "request")
        }
        task.update(
            condition_of=index,
            condition_key=marker,
            proposition=item["proposition"],
            ancestors=[*records["tasks"][index].get("ancestors", []), marker],
            decide=[condition],
            activities=[],
            acceptance=[],
            given=givens,
            remove=list(context.positions(db, goal, "requires")),
        )
        records["tasks"].append(task)


def _resolve(records, reviews=None):
    """Fold verified implications back only into the proposition that requested them."""
    answers = {}
    reports = {r["execution"]: r.get("now") or {} for r in reviews or []}
    for index in reversed(range(len(records["rounds"]))):
        row, task = records["rounds"][index], records["tasks"][index]
        run = row["run"] or {}
        current = reports.get(run.get("execution"), {}) if reviews is not None else run
        decisions = current.get("decisions", [])
        resolved = []
        for item in decisions:
            key = index, item["proposition"]
            support = answers.get(key, [])
            support.extend(
                e["answer"]
                for e in records.get("observed", [])
                if e["proposition"] == item["proposition"] and index == 0
            )
            resolved.extend(inquiry.resolve_conditions([item], support) if support else [item])
        if index == 0:
            return resolved
        if (
            "condition_of" in task
            and run.get("status") == "completed"
            and not run.get("unverified")
            and run.get("accepted") is not False
        ):
            answers.setdefault((task["condition_of"], task["proposition"]), []).extend(resolved)
    return []


def _observe(db, directory, p, parent):
    if p.keys() - {"request", "base", "task", "observations"}:
        raise ValueError("Condition evidence must refer to the original, unchanged question")
    previous = parent["summary"]
    if "study" in previous or previous["status"] != "completed":
        raise ValueError("Expected a completed inquiry")
    records = parent["records"]
    reviews = [recheck(db, directory, run) for run in previous["executions"]]
    questions = {
        q["id"]: q
        for q in _questions(p["base"], _resolve(records, reviews))
        if q in previous["questions"]
    }
    for obs in p["observations"]:
        if obs["question"] not in questions:
            raise ValueError("Unknown or no longer supported condition in this receipt")
        q = questions[obs["question"]]
        answer = {**q["condition"], "given": q.get("given", {}), "observation": obs}
        records.setdefault("observed", []).append(
            {"proposition": q["proposition"], "answer": answer}
        )
    records.update(request=p, reviews=reviews)
    return records


def _cost(rounds):
    return {
        "explored": sum(
            (r.get(k) or {}).get("explored", 0)
            for r in rounds
            for k in ("proposal", "partial_proposal")
        ),
        "steps": sum((r["run"] or {}).get("steps", 0) for r in rounds),
        "actions": sum((r["run"] or {}).get("actions_used", 0) for r in rounds),
    }


def _collect(db, receipt, records, base):
    rounds, p = records["rounds"], records["request"]
    rows = [_summarize(db, receipt, r, p, base) for r in rounds]
    result = dict(rows[0])
    result["alternative_methods"] = _alternatives(db, rounds[0]["draft"])
    if result["goal"]:
        result["adoption_basis"] = context.read_json(Facts(db, result["goal"]), "adoptionBasis", {})
    for k in (
        "plans",
        "executions",
        "proposals",
        "work",
        "reused",
        "questions",
        "claim_results",
        "activities",
        "derivations",
        "premises",
        "conditions",
        "unverified",
    ):
        result[k] = [entry for row in rows for entry in row.get(k, [])]
    coverage = [
        q["coverage"]
        for r in rounds
        for q in (r["proposal"], r.get("partial_proposal"))
        if q and q.get("coverage")
    ]
    result["coverage"] = {
        **_cost(rounds),
        "searches": coverage,
        "complete": bool(coverage)
        and all(c["complete"] for c in coverage)
        and len(rows) == len(records["tasks"]),
    }
    if result["decisions"] and "design" not in records:
        decisions = result["decisions"] = _resolve(records, records.get("reviews"))
        result["questions"] = [
            q for q in rows[0]["questions"] if not isinstance(q, dict) or "condition" not in q
        ]
        result["questions"].extend(_questions(receipt, decisions))
        result["conditions"] = sorted(
            {*result["conditions"], *(c for d in decisions for c in d.get("conditions", []))}
        )
        if any(
            d.get("direction")
            and d.get("expect", d["direction"]) != d["direction"]
            and d["verdict"] in ("pass", "fail")
            for d in decisions
        ):
            result["accepted"] = False
        elif result["accepted"] is not False:
            if any(d["verdict"] not in ("pass", "fail") for d in decisions):
                result["accepted"] = None
            elif (
                result["status"] == "completed"
                and not result["unverified"]
                and not result["conditions"]
                and all(d.get("evidence") for d in decisions)
                and any(e.get("condition_answer") for d in decisions for e in d["evidence"])
            ):
                result["accepted"] = True
    if p.get("observations"):
        result["work"] = []
        result["coverage"] = {
            **result["coverage"],
            "actions": 0,
            "steps": 0,
            "explored": 0,
            "searches": [],
            "complete": False,
        }
        result["changes"] = {"observations": [obs["question"] for obs in p["observations"]]}
    if "design" in records:
        study = records["design"]
        comparison = studies.compare(study, rows)
        studies.check(study, rows, comparison)
        records["study"] = comparison
        result.pop("study_context", None)
        result.pop("judgment", None)
        result.update(
            study=comparison,
            outputs={row["goal"]: row["outputs"] for row in rows},
            status="completed" if comparison["complete"] else "partial",
            accepted=True if comparison["complete"] else None,
        )
    if rows[-1]["status"] in _PAUSED:
        result.update(status=rows[-1]["status"], accepted=None)
        for k in ("reason", "action_key"):
            if k in rows[-1]:
                result[k] = rows[-1][k]
    return result


def _advance_rounds(db, invoke, receipt, records, base, pending):
    from .route import DEFAULT_SEARCH_BUDGET

    p, rounds = records["request"], records["rounds"]
    limits = records["limits"]
    if p.get("base") != records["tasks"][0].get("base"):
        original = records["tasks"][0].get("base")
        base = _read(db, original)["summary"] if original else None
    for index, task in enumerate(records["tasks"]):
        if index < len(rounds) and (rounds[index]["run"] or rounds[index].get("issues")):
            continue
        cost = _cost(rounds[:index])
        budget = records["search_budget"] - cost["explored"]
        steps = limits.get("max_steps", 1000) - cost["steps"]
        actions = limits.get("max_actions", 1000) - cost["actions"]
        if index == len(rounds):
            if budget <= 0 or steps <= 0:
                records["remaining"] = {
                    "reason": "search_budget_exhausted" if budget <= 0 else "max_steps",
                    "from": index,
                }
                break
            execution = f"{receipt}/run/{index}"
            row = dict(draft=None, proposal=None, plan=None, run=None, execution=execution)
            rounds.append(row)
            if "study_context" in task:
                row["study_context"] = task["study_context"]
            local = {
                **task,
                "search_budget": min(budget, task.get("search_budget", DEFAULT_SEARCH_BUDGET)),
            }
            independent = "study_context" in task or "condition_of" in task
            prior = base
            if "condition_of" in task:
                origin = rounds[task["condition_of"]]["draft"]["document"]["@id"]
                prior = {"goal": origin, "methods": []}
            issues = _plan(db, invoke, row, local, prior, execution, independent=independent)
            if issues and not (
                not independent
                and not row["plan"]
                and _partial(db, invoke, row, local, issues, execution)
            ):
                row["issues"] = issues
                continue
        row = rounds[index]
        # Append before dispatch. The longest checkpoint survives a crash between rounds.
        checkpoint = Quad(
            NamedNode(receipt),
            n("pendingWork"),
            Literal(context.literal(records)["@value"]),
            ws.REGISTRY,
        )
        if checkpoint not in pending:
            db.add(checkpoint)
            pending.append(checkpoint)
        opts = {"max_steps": steps, "max_actions": actions}
        if "deadline" in limits:
            opts["deadline"] = limits["deadline"]
        if row.get("resume"):
            opts.update({k: p[k] for k in ("answer", "observed_action") if k in p})
            if "max_actions" not in p:
                opts.pop("max_actions")
        row["run"] = invoke(
            "resume" if row.get("resume") else "run",
            plan=row["plan"]["plan_graph"],
            execution=row["execution"],
            **opts,
        )
        if row["run"]["status"] in _PAUSED:
            break
        _follow(db, records, row, index)


def advance(db, directory, invoke, p):
    from time import time_ns
    from .route import DEFAULT_SEARCH_BUDGET

    key = context.digest([directory.name, p["request"]])
    receipt = "urn:noema:graph:receipt:" + key
    node = NamedNode(receipt)
    if db.contains_named_graph(node):
        saved = _read(db, receipt)
        if context.digest(saved["records"]["request"]) != context.digest(p):
            raise ValueError("A request key is already bound to another question")
        return saved["summary"]
    parent = _read(db, p["base"]) if "base" in p else None
    base = parent["summary"] if parent else None
    pending = list(db.quads_for_pattern(node, n("pendingWork"), None, ws.REGISTRY))
    continuing = base and base["status"] in _PAUSED
    limits = {key: p[key] for key in ("max_actions", "deadline", "max_steps") if key in p}
    if not continuing and ("answer" in p or "observed_action" in p):
        raise ValueError("Expected a waiting execution")
    if pending:
        records = max((json.loads(q.object.value) for q in pending), key=lambda r: len(r["rounds"]))
        if context.digest(records["request"]) != context.digest(p):
            raise ValueError("Retry the original request before changing the question")
    elif "observations" in p:
        records = _observe(db, directory, p, parent)
    elif continuing:
        if p.keys() - {
            "request",
            "task",
            "base",
            "answer",
            "observed_action",
            "deadline",
            "max_steps",
            "max_actions",
        }:
            raise ValueError("Resume the original execution without replacing its inputs")
        records = {**parent["records"], "request": p}
        # Step ceilings can be raised on resume. Action caps and deadlines stay
        # pinned across every round, including a pause between two executions.
        fixed = records["limits"]
        if ("max_actions" in p and p["max_actions"] != fixed.get("max_actions", 1000)) or (
            "deadline" in p and p["deadline"] != fixed.get("deadline")
        ):
            raise ValueError("External action budget is fixed for this request")
        fixed["max_steps"] = p.get("max_steps", 1000)
        if records.pop("remaining", None):
            if "answer" in p or "observed_action" in p:
                raise ValueError("No pending action between rounds")
        else:
            records["rounds"][-1].update(run=None, resume=True)
    else:
        records = dict(
            request=p,
            rounds=[],
            tasks=[p],
            limits=limits,
            search_budget=p.get("search_budget", DEFAULT_SEARCH_BUDGET),
        )
        if "study" in p:
            records.update(tasks=studies.expand(p), design=p["study"])
    if "observations" not in p:
        _advance_rounds(db, invoke, receipt, records, base, pending)
    summary = _collect(db, receipt, records, base)
    if "remaining" in records:
        summary["questions"].append(records["remaining"])
        if records["remaining"]["reason"] == "max_steps":
            summary.update(status="limit", reason="max_steps", accepted=None)
    records["draft"] = records["rounds"][0]["draft"]
    links = {*summary["proposals"], *summary["plans"], *summary["executions"]}
    for row in records["rounds"]:
        for item in (row, row.get("partial", {})):
            if "document" in item.get("draft", {}):
                links.add(item["draft"]["document"]["@id"])
    if p.get("base"):
        links.add(p["base"])
    encoded = context.literal({"summary": summary, "records": records})["@value"]
    recorded = time_ns()
    policy = []
    if p.get("project_adoption"):
        if not summary["goal"]:
            raise ValueError("Set a method convention with a named question")
        declaration = {
            "time": recorded,
            "receipt": receipt,
            "adopt": p["adopt"],
            "basis": summary["adoption_basis"],
        }
        policy.append(
            Quad(
                ws.REGISTRY,
                n("methodPolicy"),
                Literal(context.literal(declaration)["@value"]),
                ws.REGISTRY,
            )
        )
    db.extend(
        [
            *policy,
            Quad(node, ws.KIND, Literal("receipt"), ws.REGISTRY),
            Quad(node, RDF_TYPE, n("Receipt"), node),
            Quad(node, n("workRecord"), Literal(encoded), node),
            *(
                Quad(node, n("observationRecord"), Literal(context.literal(obs)["@value"]), node)
                for obs in p.get("observations", [])
            ),
            Quad(node, n("taskName"), Literal(summary["task"]), node),
            Quad(node, n("recordedAt"), Literal(recorded), node),
            *(Quad(node, n("usesGraph"), NamedNode(graph), node) for graph in links),
        ]
    )
    for quad in pending:
        db.remove(quad)
    return json.loads(encoded)["summary"]
