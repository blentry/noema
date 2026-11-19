"""Validation and fair scheduling for immutable AND/OR planning generations."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Set
from graphlib import CycleError, TopologicalSorter
from typing import Any
from urllib.parse import quote

from .methods import PlanningOperation
from .state import ResearchError, _ref

PLAN_SCHEMA = 1
DEPENDENCY_SCHEMA = 2
SOURCE_ROLES = frozenset({"target", "saved_recipe", "provider_contract", "parameter_bindings"})
Record = dict[str, Any]


def _task_id(method: str, version: str, operation: str, branch: str) -> str:
    suffix = "" if branch == "default" else "#" + branch
    return f"{method}@{version}:{operation}{suffix}"


def route_task_id(route: Record) -> str:
    """Return the scheduler identity of an operation, saved route, or route content."""
    content = route.get("content", route)
    return route.get("task_id") or content.get("plan_task_id") or _task_id(
        content.get("method_id", "autonomous-research"), content.get("method_version", "1"),
        content["route_kind"], content.get("interpretation_id", "default"),
    )


def operation_record(
    method_id: str, operation: PlanningOperation, version: str = "1",
    interpretation_id: str = "default",
) -> dict[str, Any]:
    return {
        "task_id": _task_id(method_id, version, operation.operation_id, interpretation_id),
        "method_id": method_id,
        "method_version": version,
        "operation_id": operation.operation_id,
        "interpretation_id": interpretation_id,
        "handles_obligations": list(operation.handles_obligations),
        "required_inputs": list(operation.required_inputs),
        "produces": list(operation.produces),
    }


def missing_inputs(operation: Record | PlanningOperation, available_roles: Set[str]) -> set[str]:
    """Return the declared input roles still absent from this interpretation."""
    required = operation["required_inputs"] if isinstance(operation, dict) else operation.required_inputs
    return set(required).difference(available_roles)


def _strings(values: Any, *, nonempty: bool = False) -> bool:
    return (
        isinstance(values, list) and (bool(values) or not nonempty)
        and all(isinstance(value, str) and value for value in values)
        and len(values) == len(set(values))
    )


def _validate_operation(record: Record) -> None:
    if not isinstance(record, dict) or any(
        not isinstance(record.get(key), str) or not record[key]
        for key in ("task_id", "operation_id", "method_id", "method_version")
    ):
        raise ResearchError("planning operations require stable task and method identities")
    branch = record.get("interpretation_id", "default")
    if not isinstance(branch, str) or not branch:
        raise ResearchError("invalid operation interpretation_id")
    for key in ("handles_obligations", "required_inputs", "produces"):
        if not _strings(record.get(key), nonempty=key == "handles_obligations"):
            raise ResearchError(f"invalid planning operation {key}")


def _branches(records: list[Record]) -> dict[str, list[Record]]:
    branches = defaultdict(list)
    ids = set()
    for record in records:
        _validate_operation(record)
        if record["task_id"] in ids:
            raise ResearchError("planning operation ids must be unique")
        ids.add(record["task_id"])
        branches[record.get("interpretation_id", "default")].append(record)
    return branches


def _handles(record: Record, demands: set[str]) -> bool:
    return (
        not demands.isdisjoint(record["handles_obligations"])
        or not demands.isdisjoint(record["produces"])
        or ("candidate_generation" in demands and "candidate" in record["produces"])
    )


def _reachable(starts, edges):
    pending = list(starts)
    seen = set()
    while pending:
        item = pending.pop()
        if item not in seen:
            seen.add(item)
            pending.extend(edges.get(item, ()))
    return seen


def _recursive_components(edges: dict[str, set[str]]):
    """Kosaraju's two passes, yielding recursive suppliers before their consumers."""
    reverse = defaultdict(set)
    for task, inputs in edges.items():
        for required in inputs:
            reverse[required].add(task)
    finished = []
    seen = set()
    for start in edges:
        stack = [(start, False)]
        while stack:
            task, done = stack.pop()
            if done:
                finished.append(task)
            elif task not in seen:
                seen.add(task)
                stack.append((task, True))
                stack.extend((neighbor, False) for neighbor in reverse[task])
    assigned = set()
    for start in reversed(finished):
        if start in assigned:
            continue
        group = set()
        pending = [start]
        while pending:
            task = pending.pop()
            if task not in assigned:
                assigned.add(task)
                group.add(task)
                pending.extend(edges[task])
        if len(group) > 1 or start in edges[start]:
            yield group


def _operation_states(roots, suppliers):
    # Keep the producer choices for each input separate: every input needs a witness.
    edges = {task: {p for choices in inputs.values() for p in choices}
             for task, inputs in suppliers.items()}
    reachable = _reachable(roots, edges)
    components = {}
    dead = set()
    for group in _recursive_components({task: edges[task] for task in reachable}):
        # Find the exits before enumerating paths. A closed component is
        # unresolved, even when it offers many mutually recursive producers.
        available = {
            task: [set(choices) - dead for choices in suppliers[task].values()]
            for task in group
        }
        unresolved = group.copy()
        while unresolved:
            grounded = {
                task for task in unresolved
                if all(not choices or choices - unresolved for choices in available[task])
            }
            if not grounded:
                break
            unresolved -= grounded
        dead.update(unresolved)
        components.update(dict.fromkeys(group, group))

    # Only an ancestor in the same component can close a cycle. The depth is
    # bounded by the number of registered operations, including for retyped outputs.
    pending = [(task, frozenset()) for task in roots]
    states = {}
    sorter = TopologicalSorter()
    while pending:
        state = pending.pop()
        if state in states:
            continue
        task, excluded = state
        path = excluded | {task}
        children = {
            producer: (producer, path.intersection(components.get(producer, ())))
            for producer in sorted(edges[task] - dead - path)
        }
        states[state] = children
        sorter.add(state, *children.values())
        pending.extend(children.values())
    for state in sorter.static_order():
        yield state, states[state], dead


def _branch_graph(records: list[Record], demands: set[str], sources: Set[str], branch: str):
    operations = {op["task_id"]: op for op in records}
    roots = [op["task_id"] for op in records if _handles(op, demands)]
    producers = defaultdict(list)
    for op in records:
        for role in op["produces"]:
            producers[role].append(op["task_id"])
    suppliers = {
        op["task_id"]: {role: producers[role] for role in op["required_inputs"] if role not in sources}
        for op in records
    }

    nodes = {}
    variants = defaultdict(dict)
    suffix = "" if branch == "default" else ":" + quote(branch, safe="")

    def intern(base, kind, refs=(), **fields):
        # Two consumers may reach a recursive supplier with different legal
        # alternatives. Share identical dependency lists and keep both variants.
        signature = tuple(refs)
        known = variants[base]
        if base in nodes and nodes[base]["kind"] != kind:
            raise ResearchError("plan node ids must be unique")
        if signature not in known:
            node_id = base if not known else f"variant:{len(known)}:{base}"
            if node_id in nodes:
                raise ResearchError("plan node ids must be unique")
            node = {**fields, "id": node_id, "kind": kind, "interpretation_id": branch}
            if kind == "task":
                node["depends_on"] = list(refs)
            elif kind in {"all_of", "any_of"}:
                node["members"] = list(refs)
            nodes[node_id] = node
            known[signature] = node_id
        return known[signature]

    def task(op, inputs):
        dependencies = ["operationalize"]
        if inputs:
            dependencies.append(intern("inputs:" + op["task_id"], "all_of", inputs))
        return intern(op["task_id"], "task", dependencies, **op, status_source="route_record")

    resolved = {}
    for state, children, dead in _operation_states(roots, suppliers):
        task_id, _ = state
        op = operations[task_id]
        inputs = []
        for role in op["required_inputs"]:
            role_id = "input:" + quote(role, safe="") + suffix
            if role in sources:
                inputs.append(intern(role_id, "source", input_role=role))
                continue
            live = [p for p in suppliers[task_id][role] if p not in dead]
            options = [resolved[children[p]] for p in live if p in children and children[p] in resolved]
            if live and not options:
                break  # Every supplier would revisit an operation on this path.
            kind = "any_of" if options else "open"
            inputs.append(intern(role_id, kind, options, input_role=role))
        else:
            resolved[state] = task(op, inputs)

    root_tasks = [resolved[(task_id, frozenset())] for task_id in roots]
    used = _reachable(root_tasks, {
        name: node.get("members", node.get("depends_on", [])) for name, node in nodes.items()
    })
    # A speculative path may have claimed the canonical ID and then failed a
    # later AND input. Give the published task its stable ID, preferring roots.
    roots_used = set(root_tasks)
    names = {"operationalize": "operationalize"}
    for base, forms in variants.items():
        retained = [name for name in forms.values() if name in used]
        retained.sort(key=lambda name: name not in roots_used)
        for index, name in enumerate(retained):
            names[name] = base if index == 0 else f"variant:{index}:{base}"
    result = []
    for name, node in nodes.items():
        if name in used:
            node["id"] = names[name]
            for key in ("members", "depends_on"):
                if key in node:
                    node[key] = [names[ref] for ref in node[key]]
            result.append(node)
    return result, [names[name] for name in root_tasks]


def relevant_operations(records: list[Record], demands: set[str], source_roles: Set[str]) -> list[Record]:
    """Return reachable operation records for one interpretation in registry order."""
    branches = _branches(records)
    if not branches:
        return []
    if len(branches) != 1:
        raise ResearchError("relevance requires one interpretation")
    nodes, _ = _branch_graph(records, demands, source_roles, next(iter(branches)))
    used = {node["task_id"] for node in nodes if node["kind"] == "task"}
    return [op for op in records if op["task_id"] in used]


def build_generation(
    root_problem_ref: dict[str, Any],
    input_state_ref: dict[str, Any],
    operations: list[dict[str, Any]],
    *,
    generation: int,
    parent_ref: dict[str, Any] | None = None,
    registry_key: str | None = None,
) -> dict[str, Any]:
    """Build the shared required work, alternative methods, and root acceptance."""
    if type(generation) is not int or generation < 1:
        raise ResearchError("plan generation must be a positive integer")
    state = _ref(input_state_ref, "input_state_ref")
    branches = _branches(operations) or {"default": []}
    nodes = [
        {"id": "operationalize", "kind": "task", "operation_id": "operationalize",
         "depends_on": [], "status_source": "root_record"},
    ]
    required = ["operationalize"]
    for branch_id, branch in sorted(branches.items()):
        suffix = "" if branch_id == "default" else ":" + branch_id
        group_id = "candidate_generation" + suffix
        accept_id = "root_acceptance" + suffix
        dependencies, producers = _branch_graph(branch, {"candidate_generation"}, SOURCE_ROLES, branch_id)
        nodes.extend(dependencies)
        if not producers:
            open_id = "open:" + group_id
            nodes.append({"id": open_id, "kind": "open", "interpretation_id": branch_id,
                          "obligation": "candidate_generation"})
            producers = [open_id]
        nodes.append({"id": group_id, "kind": "any_of", "members": producers,
                      "interpretation_id": branch_id, "obligation": "candidate_generation"})
        nodes.append({
            "id": accept_id, "kind": "task", "operation_id": "accept",
            "interpretation_id": branch_id,
            "depends_on": [group_id], "status_source": "root_record",
        })
        required.extend([group_id, accept_id])
    nodes.append({"id": "root_goal", "kind": "all_of", "members": required})
    plan = {
        "role": "PlanGeneration",
        "schema": DEPENDENCY_SCHEMA,
        "root_problem_ref": root_problem_ref,
        "input_state_ref": input_state_ref,
        "published_state_ref": {
            "id": state.id,
            "revision": state.revision + 1,
        },
        "generation": generation,
        "parent_ref": parent_ref,
        "registry_key": registry_key,
        "nodes": nodes,
        "execution": "one_ready_task_then_replan",
        "search": "bounded_fair_round_robin",
        "claim": "one_validated_candidate_per_required_interpretation_may_answer_root",
    }
    validate_generation(plan)
    return plan


def validate_generation(plan: dict[str, Any]) -> None:
    if not isinstance(plan, dict):
        raise ResearchError("plan generation must be an object")
    schema = plan.get("schema")
    if (plan.get("role") != "PlanGeneration" or type(schema) is not int
            or schema not in {PLAN_SCHEMA, DEPENDENCY_SCHEMA}):
        raise ResearchError("unsupported plan generation schema")
    nodes = plan.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ResearchError("plan nodes must be a nonempty array")
    by_id: dict[str, dict[str, Any]] = {}
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            raise ResearchError("plan node requires an id")
        if node["id"] in by_id:
            raise ResearchError("plan node ids must be unique")
        by_id[node["id"]] = node
    edges: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        kind = node.get("kind")
        if not isinstance(kind, str):
            raise ResearchError("unknown plan node kind")
        if kind == "task":
            dependencies = node.get("depends_on")
            if not _strings(dependencies) or "members" in node:
                raise ResearchError("task dependencies must be a unique list")
            edges[node["id"]].extend(dependencies)
        elif kind in {"all_of", "any_of"}:
            members = node.get("members")
            if not _strings(members, nonempty=True) or "depends_on" in node:
                raise ResearchError("plan groups need unique members")
            edges[node["id"]].extend(members)
        elif schema == DEPENDENCY_SCHEMA and kind in {"source", "open"}:
            if "members" in node or "depends_on" in node:
                raise ResearchError("source and open nodes must be leaves")
        else:
            raise ResearchError("unknown plan node kind")
        if any(ref not in by_id for ref in edges[node["id"]]):
            raise ResearchError("plan dependency references an unknown node")

    try:
        TopologicalSorter(edges).prepare()
    except CycleError as exc:
        raise ResearchError("plan generation must be acyclic") from exc
    if "root_goal" not in by_id or by_id["root_goal"]["kind"] != "all_of":
        raise ResearchError("plan requires an all-of root goal")
    if schema == DEPENDENCY_SCHEMA:
        if type(plan.get("generation")) is not int or plan["generation"] < 1:
            raise ResearchError("plan generation must be a positive integer")
        _ref(plan.get("root_problem_ref"), "root_problem_ref")
        if plan.get("parent_ref") is not None:
            _ref(plan["parent_ref"], "parent_ref")
        state = _ref(plan.get("input_state_ref"), "input_state_ref")
        published = _ref(plan.get("published_state_ref"), "published_state_ref")
        if published.id != state.id or published.revision != state.revision + 1:
            raise ResearchError("published state must follow the plan input state")
        _validate_dependencies(by_id, edges)


def _validate_dependencies(nodes: dict[str, Record], edges: dict[str, list[str]]) -> None:
    if _reachable(["root_goal"], edges) != nodes.keys():
        raise ResearchError("every plan node must be reachable from the root")
    operationalize = nodes.get("operationalize", {})
    if (operationalize.get("operation_id") != "operationalize"
            or operationalize.get("depends_on") != []):
        raise ResearchError("plan requires the shared operationalize task")
    branches = set()
    for name, node in nodes.items():
        if name in {"root_goal", "operationalize"}:
            continue
        branch = node.get("interpretation_id")
        if not isinstance(branch, str) or not branch:
            raise ResearchError("dependency node requires an interpretation")
        branches.add(branch)
        children = [nodes[ref] for ref in edges[name] if ref != "operationalize"]
        if any(child.get("interpretation_id") != branch for child in children):
            raise ResearchError("plan dependency crosses interpretation boundaries")
        kind = node["kind"]
        role = node.get("input_role")
        if kind == "task" and "task_id" in node:
            _validate_operation(node)
            if "operationalize" not in edges[name]:
                raise ResearchError("operation requires operationalize")
            required = node["required_inputs"]
            if required:
                if len(children) != 1 or children[0]["kind"] != "all_of":
                    raise ResearchError("required inputs need an all-of group")
                leaves = [nodes[ref] for ref in children[0]["members"]]
                if any(leaf["kind"] not in {"open", "source", "any_of"} for leaf in leaves):
                    raise ResearchError("required inputs must reference typed input nodes")
                inputs = [leaf.get("input_role") for leaf in leaves]
                if not _strings(inputs) or set(inputs) != set(required):
                    raise ResearchError("input roles must match the operation declaration")
            elif children:
                raise ResearchError("unexpected input dependencies")
        elif kind == "source":
            if not isinstance(role, str) or role not in SOURCE_ROLES:
                raise ResearchError("unknown source input role")
        elif kind == "open":
            typed_input = isinstance(role, str) and bool(role) and "obligation" not in node
            demanded = role is None and node.get("obligation") == "candidate_generation"
            if not (typed_input or demanded):
                raise ResearchError("open node requires an input role or an obligation")
        elif kind == "any_of" and role is not None:
            if (not isinstance(role, str) or not role or len(children) != len(edges[name])
                    or any(child["kind"] != "task" or role not in child.get("produces", [])
                           for child in children)):
                raise ResearchError("input producer must declare the matching output role")

    required_groups = {"operationalize"}
    for branch in branches:
        suffix = "" if branch == "default" else ":" + branch
        group_id = "candidate_generation" + suffix
        accept_id = "root_acceptance" + suffix
        group = nodes.get(group_id, {})
        accept = nodes.get(accept_id, {})
        if (group.get("kind") != "any_of" or group.get("interpretation_id") != branch
                or group.get("obligation") != "candidate_generation"
                or accept.get("operation_id") != "accept" or accept.get("depends_on") != [group_id]
                or accept.get("interpretation_id") != branch):
            raise ResearchError("interpretation requires candidate generation and root acceptance")
        for ref in group["members"]:
            child = nodes[ref]
            if child["kind"] == "open" and child.get("obligation") == "candidate_generation":
                continue
            if "task_id" not in child or not _handles(child, {"candidate_generation"}):
                raise ResearchError("candidate generation requires a candidate-producing operation")
        required_groups.update([group_id, accept_id])
    if not branches or set(edges["root_goal"]) != required_groups:
        raise ResearchError("root must require candidate generation and acceptance for every interpretation")


def fair_operation_order(
    operations: list[dict[str, Any]], attempt_order: list[str]
) -> list[dict[str, Any]]:
    """Rotate alternatives by their most recent attempt, preserving registry order."""
    latest = {task_id: index for index, task_id in enumerate(attempt_order)}
    return sorted(operations, key=lambda item: latest.get(route_task_id(item), -1))
