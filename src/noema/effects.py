"""Check the reachable program before advancing a question without intervention."""

from pyoxigraph import Literal, NamedNode

from .knowledge import n
from .workflow import Program


def questions(db, plan, execution, *, independent=False):
    program = Program(db, NamedNode(plan["plan_graph"]), NamedNode(execution))
    route = plan["candidates"][0]
    requested = {a["position"] for a in route.get("inquiry", {}).get("activities", [])}
    issues = []

    def check(node, position, delegated=False, required=True):
        effects = program.values(node, n("effect"))
        if not required and not effects:
            return
        known = (
            {Literal("pure")}
            if independent
            else {Literal("pure"), Literal("read"), Literal("external")}
        )
        if delegated:
            known.add(Literal("delegated"))
        if not effects or effects - known:
            issues.append({"reason": "unknown_effect", "state": node.value})
        elif Literal("external") in effects and position not in requested:
            issues.append({"reason": "activity_required", "state": node.value})

    for step in route["steps"]:
        if any(step["resources"].values()) and step["position"] not in requested:
            issues.append({"reason": "activity_required", "component": step["component"]})

    # An activity authorizes its own call tree, never a sibling in the same plan.
    pending = [(program.entry, None, False)]
    seen = set()
    while pending:
        name, position, delegated = pending.pop()
        if (name, position, delegated) in seen:
            continue
        seen.add((name, position, delegated))
        node, state = NamedNode(name), program.states[name]
        for edge, dest in state.edges.items():
            if edge != "entry":
                pending.append((dest, position, delegated))
        pending.extend((dest, position, delegated) for dest in state.branches)
        if state.kind == "Invoke":
            if position is None:
                position = int(program.one(node, "stepPosition", graph=program.header).value)
                if independent and not state.required:
                    issues.append({"reason": "no_independent_check", "state": name})
            child = program.one(node, "invokes")
            check(node, position, required=False)
            check(child, position, bool(state.delegated_source))
            if state.implementation and state.implementation != child:
                check(state.implementation, position)
            for member in state.coverage.values():
                check(member.component, position)
            pending.append((state.edges["entry"], position, bool(state.delegated_source)))
        elif independent and state.kind == "External":
            issues.append({"reason": "needs_intervention", "state": name})
        elif state.kind in ("Bound", "Check") and state.connection is None:
            check(node, position, delegated and state.kind == "Bound", required=not state.checker)
            if state.checker:
                check(state.checker, position)
    return issues
