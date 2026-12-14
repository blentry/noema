"""Decide concrete claims from alternatives, retaining the observations behind each proof."""

from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
import json

from pyoxigraph import Literal, NamedNode

from .knowledge import n
from .rdf import RDF_TYPE


@dataclass(frozen=True)
class Subject:
    claim: str
    invocation: str
    bindings: tuple = ()
    component: str = ""
    component_graph: str = ""
    implementation: str = ""
    implementation_graph: str = ""
    coverage: str = ""
    scope: str = ""


@dataclass(frozen=True)
class Proof:
    subject: Subject
    event: str
    outcome: str
    conditions: frozenset = frozenset()
    premises: tuple = ()
    independent: bool = False


@dataclass(frozen=True)
class Decision:
    verdict: str
    conditions: frozenset = frozenset()
    evidence: frozenset = frozenset()


def weigh(alternatives, *, conflict=False, incomplete=False):
    """The alternatives are disjunctive. Each one's required observations are conjunctive."""
    positive = set()
    conditional = {}
    for proof in alternatives:
        direction = proof["verdict"]
        conditions = set(proof["conditions"])
        for need in proof.get("requirements", ()):
            if need.get("direction") != need["expect"]:
                proof["usable"] = False
                break
            conditions.update(need["conditions"])
        else:
            proof["usable"] = True
            proof["conditions"] = sorted(conditions)
            if direction == "unknown":
                continue
            if conditions:
                choice = sorted(conditions)
                previous = conditional.get(direction)
                if previous is None or (len(choice), choice) < (len(previous), previous):
                    conditional[direction] = choice
            else:
                positive.add(direction)
    if conflict or "conflict" in positive or len(positive) > 1:
        return {"verdict": "conflict"}
    if incomplete:
        return {"verdict": "unknown"}
    if positive:
        (direction,) = positive
        if conditional.keys() - positive:
            return {"verdict": "unknown"}
        return {"verdict": direction, "direction": direction}
    if len(conditional) == 1 and "conflict" not in conditional:
        ((direction, conditions),) = conditional.items()
        return {"verdict": "conditional", "direction": direction, "conditions": conditions}
    return {"verdict": "unknown"}


_CONTEXT = {
    "claim": "claim",
    "invocation": "invocation",
    "component": "component",
    "component_graph": "componentGraph",
    "implementation": "implementation",
    "implementation_graph": "implementationGraph",
    "scope": "scope",
    "coverage": "coverage",
}


def _id(subject):
    raw = json.dumps(vars(subject), sort_keys=True).encode()
    return NamedNode("urn:noema:claim-instance:" + sha256(raw).hexdigest())


def _proof_id(proof):
    return NamedNode(f"{_id(proof.subject).value}/proof/{proof.event.rsplit(':', 1)[-1]}")


def _describe(j, node, subject):
    for field, prop in _CONTEXT.items():
        if value := getattr(subject, field):
            j.add(node, prop, NamedNode(value))
    for i, (key, artifact, origins) in enumerate(subject.bindings):
        binding = NamedNode(f"{node.value}/binding/{i}")
        j.add(node, "artifactBinding", binding)
        j.add(binding, "dataKey", Literal(key))
        j.add(binding, "artifact", NamedNode(artifact))
        for origin in origins:
            j.add(binding, "origin", NamedNode(origin))


def record(j, proof):
    """Persist each alternative with the microstep, before a possible restart."""
    subject = _id(proof.subject)
    node = _proof_id(proof)
    j.add(NamedNode(proof.subject.invocation), "checkedInstance", subject)
    j.add(j.root, "proof", node)
    j.add(node, RDF_TYPE, n("ClaimProof"))
    j.add(node, "claimInstance", subject)
    j.add(node, "evidence", NamedNode(proof.event))
    j.add(node, "outcome", Literal(proof.outcome))
    j.add(node, "independent", Literal(proof.independent))
    j.conditions(node, proof.conditions)
    for name in proof.premises:
        j.add(node, "premise", _id(replace(proof.subject, claim=name)))
        j.add(node, "premiseClaim", NamedNode(name))
    _describe(j, subject, proof.subject)


def _subject(values, node):
    fields = {key: term.value for key, prop in _CONTEXT.items() for term in values(node, prop)}
    bindings = []
    for binding in values(node, "artifactBinding"):
        (key,) = values(binding, "dataKey")
        (artifact,) = values(binding, "artifact")
        bindings.append(
            (key.value, artifact.value, tuple(sorted(v.value for v in values(binding, "origin"))))
        )
    return Subject(**fields, bindings=tuple(sorted(bindings)))


def _observations(root, values):
    for node in values(root, "proof"):
        (instance,) = values(node, "claimInstance")
        (evidence,) = values(node, "evidence")
        (outcome,) = values(node, "outcome")
        yield Proof(
            _subject(values, instance),
            evidence.value,
            outcome.value,
            frozenset(v.value for v in values(node, "condition") | values(instance, "condition")),
            tuple(sorted(v.value for v in values(node, "premiseClaim"))),
            Literal(True) in values(node, "independent"),
        )


def obligation(j, subject, conditions, *, optional=False):
    node = _id(subject)
    j.add(j.root, "claimTarget", node)
    if optional:
        j.add(node, "optional", Literal(True))
    j.conditions(node, conditions)
    _describe(j, node, subject)
    return node


def require_current(j, invocation, bindings):
    """A proof before a later write describes the earlier value, not the delivery."""
    for instance in j.values(invocation, "checkedInstance"):
        subject = _subject(j.values, instance)
        if not any(key in bindings for key, _, _ in subject.bindings):
            continue
        current = tuple(bindings.get(k, (k, a, o)) for k, a, o in subject.bindings)
        if current != subject.bindings:
            replacement = replace(subject, bindings=current)
            node = _id(replacement)
            j.add(instance, "supersededBy", node)
            j.add(j.root, "claimTarget", node)
            _describe(j, node, replacement)


def judge(j, judgment, acceptance):
    # The last, rejecting check and its judgment are committed atomically.
    pending = defaultdict(set)
    for s, p, o in j.facts:
        pending[s, p].add(o)

    def values(node, prop):
        return pending[node, n(prop)].union(j.values(node, prop))

    proofs = list(_observations(j.root, values))
    by_subject = defaultdict(list)
    for proof in proofs:
        by_subject[proof.subject].append(proof)
    required = [_subject(values, node) for node in values(j.root, "claimTarget")]
    missing = acceptance - {s.claim for s in (*by_subject, *required)}
    required.extend(Subject(name, j.root.value) for name in missing)
    results = decide(proofs, required)
    selected = {}
    for subject, decision in results.items():
        instance = _id(subject)
        if decision.verdict == "unknown":
            decision = replace(
                decision, conditions=frozenset(c.value for c in values(instance, "condition"))
            )
        if not values(instance, "supersededBy") and (
            subject.claim in acceptance or not values(instance, "optional")
        ):
            selected[subject] = decision
        item = NamedNode(instance.value + "/judgment")
        j.add(judgment, "claimJudgment", item)
        j.add(item, RDF_TYPE, n("Judgment"))
        j.add(item, "claimInstance", instance)
        j.add(item, "claim", NamedNode(subject.claim))
        j.add(item, "verdict", Literal(decision.verdict))
        j.conditions(item, decision.conditions)
        if subject.claim in missing:
            _describe(j, instance, subject)
        for event in decision.evidence:
            j.add(item, "evidence", NamedNode(event))
        for proof in by_subject[subject]:
            j.add(item, "proof", _proof_id(proof))
    return selected


def report(j, judgment):
    results = []
    for item in sorted(j.values(judgment, "claimJudgment"), key=str):
        instance = j.one(item, "claimInstance")
        subject = _subject(j.values, instance)
        results.append(
            {
                **{k: getattr(subject, k) for k in _CONTEXT if getattr(subject, k)},
                "bindings": [
                    {"data_key": k, "artifact": a, "origins": list(o)}
                    for k, a, o in subject.bindings
                ],
                "judgment": item.value,
                "verdict": j.one(item, "verdict").value,
                "conditions": sorted(c.value for c in j.values(item, "condition")),
                "evidence": sorted(e.value for e in j.values(item, "evidence")),
                "proofs": sorted(p.value for p in j.values(item, "proof")),
            }
        )
    return results


def decide(proofs, required=()):
    """Start without assumptions: a cycle alone can never provide its own first witness."""
    alternatives = defaultdict(list)
    for subject in required:
        alternatives[subject] = []
    for proof in proofs:
        alternatives[proof.subject].append(proof)
    decisions = {subject: Decision("unknown") for subject in alternatives}
    # A negative observation cannot be outvoted by positive observations. A
    # disputed claim is never a usable premise, even while building the closure.
    blocked = {p.subject for p in proofs if p.outcome == "fail"}
    # Read the preceding round only. An acyclic proof has at most one level
    # per subject; an observation already used below cannot justify itself.
    for _ in range(len(alternatives)):
        previous = decisions.copy()
        for subject, choices in alternatives.items():
            positive, negative = [], []
            for proof in choices:
                if proof.outcome not in ("pass", "fail"):
                    continue
                needs = [replace(subject, claim=name) for name in proof.premises]
                if any(
                    key in blocked
                    or key not in previous
                    or previous[key].verdict not in ("pass", "conditional")
                    or proof.event in previous[key].evidence
                    for key in needs
                ):
                    continue
                conditions = proof.conditions.union(*(previous[key].conditions for key in needs))
                evidence = frozenset([proof.event]).union(
                    *(previous[key].evidence for key in needs)
                )
                (positive if proof.outcome == "pass" else negative).append((conditions, evidence))
            if not (positive or negative):
                continue
            if positive and negative:
                limits = frozenset().union(*(c for c, _ in positive + negative))
                events = frozenset().union(*(e for _, e in positive + negative))
                result = Decision("conflict", limits, events)
            else:
                limits, events = min(
                    positive or negative,
                    key=lambda pair: (len(pair[0]), len(pair[1]), sorted(pair[0]), sorted(pair[1])),
                )
                result = Decision(
                    "fail" if negative else "conditional" if limits else "pass", limits, events
                )
            decisions[subject] = result
        if previous == decisions:
            break
    return decisions
