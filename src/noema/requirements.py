"""Expand proof requirements, then bind them to the actual call inputs."""

from copy import copy
from itertools import chain

from pyoxigraph import Literal, NamedNode, Quad, Store

from . import context, inquiry


class Preview:
    """Read project facts, keeping the proposed goal and classifier writes in memory."""

    def __init__(self, project, document):
        from . import graph_workspace as ws

        self.project = project
        self.local = Store()
        graph = NamedNode(document["@id"])
        if project.contains_named_graph(graph):
            raise ValueError("The exploratory goal must be fresh")
        self.local.extend(
            [*ws.jsonld(document), Quad(graph, ws.KIND, Literal("goal"), ws.REGISTRY)]
        )

    def __contains__(self, q):
        return q in self.local or q in self.project

    def contains_named_graph(self, graph):
        return self.local.contains_named_graph(graph) or self.project.contains_named_graph(graph)

    def quads_for_pattern(self, *args):
        return chain(self.local.quads_for_pattern(*args), self.project.quads_for_pattern(*args))

    def query(self, *args, **kwargs):
        # Governance queries concern the project's existing disposition ledger.
        return self.project.query(*args, **kwargs)

    def extend(self, rows):
        self.local.extend(rows)

    def add_graph(self, graph):
        self.local.add_graph(graph)

    def flush(self):
        self.local.flush()

    def remove_graph(self, graph):
        self.local.remove_graph(graph)

    def remove(self, q):
        self.local.remove(q)


def _dependencies(candidate):
    identities = []
    for step in candidate["steps"]:
        inputs = []
        for wire in step["inputs"]:
            source = dict(wire)
            if "position" in source:
                source["position"] = identities[source["position"]]
            source.pop("mapped_key", None)
            inputs.append(source)
        contract = {
            k: v
            for k, v in step.items()
            if k not in ("inputs", "position", "input_keys", "transforms")
        }
        identities.append(context.digest([contract, list(step["input_keys"]), inputs]))
    return identities


def common_work(candidates):
    """Intersect dependency graphs without identifying repeat occurrences."""
    from collections import Counter

    paths = [_dependencies(c) for c in candidates]
    shared = set.intersection(*(set(path) for path in paths))
    for path in paths:
        shared -= {key for key, count in Counter(path).items() if count > 1}
    calls, boundary = [], set()
    for j, (candidate, path) in enumerate(zip(candidates, paths, strict=True)):
        for index, step in enumerate(candidate["steps"]):
            uses = [w for w in step["inputs"] if "position" in w]
            if path[index] in shared:
                if any(path[w["position"]] not in shared for w in uses):
                    return [], set()
                if not j:
                    calls.append(candidate["calls"][index])
            else:
                boundary.update(w["data_key"] for w in uses if path[w["position"]] in shared)
        boundary.update(
            w["data_key"]
            for w in candidate["outputs"]
            if "position" in w and path[w["position"]] in shared
        )
    return calls, boundary


def identity(question):
    return context.digest({key: question[key] for key in ("relation", "scope", "arguments")})


def explain(analysis, cards, missing_values):
    """Keep the AND inputs of each provider together, including nested alternatives."""
    from collections import defaultdict

    needs = defaultdict(list)
    for pos in reversed(analysis.get("positions", [])):
        path = tuple(pos["path"])
        if len(path) < 4:
            continue
        requirement = {
            k: pos[k] for k in ("path", "concept", "port", "supplies", "conflicts") if k in pos
        }
        if not pos["supplies"]:
            alternatives = []
            for source in pos["providers"]:
                key = (*path, source["graph"], source["component"])
                if key in needs:
                    alternatives.append({**source, "inputs": needs.pop(key)})
            if alternatives:
                requirement["alternatives"] = alternatives
        needs[path[:-1]].append(requirement)
    questions = [{"reason": "missing_value", "position": key} for key in missing_values]
    for key, card in cards.items():
        dependencies = [
            item for prefix, group in needs.items() if prefix[-2:] == key for item in group
        ]
        supplied, derived, missing, conflicts = set(), set(), set(), []
        todo = list(dependencies)
        while todo:
            need = todo.pop()
            if need.get("supplies"):
                supplied.add(need["concept"])
            elif not need.get("alternatives"):
                missing.add(need["concept"])
                for conflict in need.get("conflicts", []):
                    if conflict not in conflicts:
                        conflicts.append(conflict)
            for provider in need.get("alternatives", []):
                todo.extend(provider["inputs"])
        applicable = False
        for candidate in analysis.get("candidates", []):
            for step in candidate["steps"]:
                if (step["graph"], step["component"]) == key:
                    applicable = True
                    for wire in step["inputs"]:
                        (derived if "position" in wire else supplied).add(wire["required"])
        if applicable:
            missing.clear()
        card.update(
            applicable=applicable,
            derivable=sorted(derived),
            given_concepts=sorted(supplied),
            conflicts=conflicts,
            missing=sorted(missing),
            requirements=dependencies,
            pending_checks=card.get("claim", []),
        )
    if not analysis.get("candidates"):
        if analysis.get("coverage", {}).get("stop") == "budget":
            questions.append(
                {"reason": "search_budget_exhausted", "explored": analysis["explored"]}
            )
        for card in cards.values():
            if card["requirements"]:
                questions.append(
                    {
                        "reason": "requirements",
                        "component": card["component"],
                        "graph": card["graph"],
                        "inputs": card["requirements"],
                    }
                )
        if not questions:
            questions = analysis.get("near_matches") or [{"reason": "no_matching_declaration"}]
    return questions


def bind_activities(activities, steps):
    matches = [
        [
            i
            for i, step in enumerate(steps)
            if inquiry.describes(activity, step)
            and all(
                step["input_keys"].get(key) == value
                for key, value in activity.get("arguments", {}).items()
            )
        ]
        for activity in activities
    ]
    owners = {}
    # Augment the partial matching one activity at a time. Preserve declaration
    # order for interchangeable slots and never equate two events by value.
    for index in sorted(range(len(matches)), key=lambda i: len(matches[i])):
        queue, via, visited = [index], {}, set()
        found = None
        for item in queue:
            for position in matches[item]:
                if position in visited:
                    continue
                visited.add(position)
                if position not in owners:
                    found = item, position
                    break
                peer = owners[position]
                via[peer] = item, position
                queue.append(peer)
            if found:
                break
        if not found:
            raise ValueError("missing_activity")
        while found:
            item, position = found
            owners[position] = item
            found = via.get(item)
    assigned = {item: steps[position] for position, item in owners.items()}
    return [
        {**a, "graph": assigned[i]["graph"], "position": assigned[i]["position"]}
        for i, a in enumerate(activities)
    ]


class Requirements:
    def __init__(self, store, goal, history, proofs):
        self.goal = goal
        self.history = history
        self.records = list(proofs or ())
        self.prior = {}
        self._load(store, goal)

    def _load(self, store, goal):
        records = (
            inquiry.supported(store, goal, self.records, self.history)
            if self.records
            else [[] for _ in goal.questions]
        )
        for question, sources in zip(goal.questions, records, strict=True):
            self.prior[identity(question)] = sources

    def previous(self, store, question):
        key = identity(question)
        if key not in self.prior:
            single = copy(self.goal)
            single.questions = [question]
            self._load(store, single)
        return self.prior[key]

    def choices(self, search):
        """Each proof alternative adds only its own premises to the conjunction."""
        pending = [(tuple(self.goal.questions), frozenset(), ())]
        while pending:
            todo, expanded, calls = pending.pop()
            if not todo:
                yield calls
                continue
            search.spend()
            question, *rest = todo
            key = identity(question)
            if key in expanded:
                pending.append((rest, expanded, calls))
                continue
            expanded = expanded | {key}
            if prior := self.previous(search.dataset, question):
                needs = [p for source in prior for p in source["premises"]]
                pending.append((needs + rest, expanded, calls))
                continue
            found = False
            for component, items in search.methods.items():
                for item in items:
                    if not inquiry.matches(question, item):
                        continue
                    bindings = {
                        inquiry.argument_port(port): question["arguments"][arg]
                        for arg, port in item["arguments"].items()
                    }
                    inputs = {
                        name: bindings.get(name, concept.value)
                        for name, (concept, _) in search.ports(component, "input").items()
                    }
                    needs = inquiry.premises(item, {"input_keys": inputs})
                    pending.append((needs + rest, expanded, (*calls, [(component, bindings)])))
                    found = True
            if not found:
                search.reject("missing_decision_basis", question=question)

    def compile(self, search, steps, declarations):
        """A proposed binding is only a hint. Reconstruct every edge from actual positions."""
        goal = copy(self.goal)
        goal.questions = list(self.goal.questions)
        indices = {identity(q): i for i, q in enumerate(goal.questions)}
        previous, links = [], {}
        for i, question in enumerate(goal.questions):
            prior = self.previous(search.dataset, question)
            previous.append([s.copy() for s in prior])
            sources = [
                source
                for step, items in zip(steps, declarations, strict=True)
                for item in items
                if inquiry.matches(question, item)
                if (source := inquiry.bind(question, item, step))
            ]
            for source in [*sources, *prior]:
                for requirement in source["premises"]:
                    key = identity(requirement)
                    if key not in indices:
                        indices[key] = len(goal.questions)
                        goal.questions.append(requirement)
                    edge = {"index": indices[key], "expect": requirement["expect"]}
                    if edge not in links.setdefault(i, []):
                        links[i].append(edge)
        return inquiry.compile_plan(goal, steps, declarations, previous, search.conflicts, links)


def derivations(obligations, steps, targets, outputs):
    activities = {
        a["name"]: a["position"] for a in obligations.get("activities", []) if "name" in a
    }
    for output in outputs:
        target = targets[output["goal_key"]]
        if not target or not (activity := target.rules.get("derivedFromActivity")):
            continue
        position = activities.get(activity.value)
        pending = [output["position"]] if "position" in output else []
        visited = set()
        while pending:
            index = pending.pop()
            if index not in visited:
                visited.add(index)
                pending.extend(w["position"] for w in steps[index]["inputs"] if "position" in w)
        if position not in visited:
            raise ValueError("missing_activity_derivation")
        yield {
            "activity": activity.value,
            "position": position,
            "key": output.get("mapped_key", output["data_key"]),
        }
