"""Identify scientific obligations and combine observations for a single claim."""

from decimal import Decimal
from fractions import Fraction
import json

from .store import digest


def predicate_key(claim):
    """The question a checker asks of its named inputs or outputs."""
    return digest([claim["check_ref"], claim.get("parameters", {})])


def matches_obligation(required, offered, axis):
    return (
        predicate_key(required) == predicate_key(offered)
        and required.get("axis", axis) == axis
        and offered.get("axis", axis) == axis
        and required.get("evidence_kind", offered.get("evidence_kind"))
        == offered.get("evidence_kind")
        and offered.get("min_grade", 0) >= required.get("min_grade", 0)
    )


def measured_verdict(check, measured):
    """A definitive counterexample to either required observation refutes their conjunction."""
    if check == "refuted" or measured is False:
        return "refuted"
    if measured is None:
        return "unknown"
    return check


def missing_acquisitions(materials):
    """Explicit premises when the origin of a calculation input is unavailable."""
    return [
        f"The input with digest {item['blob_ref']} must be independent of the reference acquisition"
        for item in materials if not item.get("acquisition_id")
    ]


def conditions_for(store, evidence_refs):
    return sorted(
        {condition for ref in evidence_refs for condition in store.get(ref).get("conditions", [])}
    )


def accepted(judgment, checks):
    if judgment["verdict"] == "supported":
        return True
    return (
        judgment["verdict"] == "conditional"
        and bool(judgment.get("conditions"))
        and checks.get(judgment.get("claim"), {}).get("accept_conditional", False)
    )


def content_key(store, ref):
    """Identity of a JSON observation independent of whitespace and decimal spelling."""

    def identify(value):
        if type(value) in (Decimal, int):
            return ["number", str(Fraction(value))]
        if isinstance(value, dict):
            return ["object", [[key, identify(value[key])] for key in sorted(value)]]
        if isinstance(value, list):
            return ["array", [identify(v) for v in value]]
        return [type(value).__name__, value]

    try:
        value = json.loads(store.read(ref), parse_float=Decimal)
        return digest(identify(value))
    except (UnicodeError, ValueError, ArithmeticError):
        return ref


def holdout_identities(store, check, ref):
    origin = check["holdout_origins"][ref]
    return (
        content_key(store, ref),
        digest(["acquisition", origin["acquisition_id"], origin.get("partition")]),
    )


def holdout_key(store, check, ref):
    return holdout_identities(store, check, ref)[0]
