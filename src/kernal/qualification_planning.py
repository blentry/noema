"""Carry concrete qualification witnesses through planned component connections."""

from .qualification_scope import same_value
from .eligibility import observations_for, claim_key, eligibility


def required_claims(component, criteria=()):
    """Keep every public postcondition and apply the goal's stricter criteria to matching claims."""
    required = {claim_key(claim): claim for claim in component["contract"]["post"]}
    required.update({claim_key(claim): claim for claim in criteria})
    return list(required.values())


def assess_call(store, component_ref, realization_id, claims, inputs, *, pending=(), seq=None):
    """Find a qualified use and its observed outputs. A handoff may still supply a missing input."""
    cutoff = store.governance_seq() if seq is None else seq
    direct = eligibility(store, component_ref, realization_id, claims, inputs, seq=cutoff)
    pending = set(pending)
    if not pending and direct["status"] != "qualified":
        return direct, inputs, {}

    # A scope checker can attest many inputs. Its sample's output is only a
    # concrete witness when the sample used that exact set of input materials.
    for ref, observation in observations_for(store, component_ref, realization_id, cutoff):
        if not observation["positive"]:
            continue
        observed = observation["observed"]
        sample = observed["inputs"]
        if sample.keys() != inputs.keys() | pending or any(
            (
                sample[name] != ref
                and (
                    name not in observation["scope"].get("values", {})
                    or not same_value(store, sample[name], ref)
                )
            )
            for name, ref in inputs.items()
        ):
            continue
        support = (
            eligibility(store, component_ref, realization_id, claims, sample, seq=cutoff)
            if pending
            else direct
        )
        if support["status"] == "qualified" and ref in support["evidence_refs"]:
            return support, sample | inputs, observed["outputs"]
    return direct, inputs, {}
