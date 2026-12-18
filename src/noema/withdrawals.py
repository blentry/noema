"""Explicit workspace-scoped withdrawal and restoration records."""

from __future__ import annotations


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def withdraw(ledger, identity, *, reason):
    """Withdraw an exact source identity across the Ledger's workspace."""
    _text(identity, "Withdrawal identity")
    _text(reason, "Withdrawal reason")
    return ledger.withdraw_source(identity, reason)


def restore(ledger, withdrawal_id, *, reason):
    """Restore a prior withdrawal by its immutable withdrawal ID."""
    _text(withdrawal_id, "Withdrawal ID")
    _text(reason, "Restoration reason")
    return ledger.restore_source(withdrawal_id, reason)


def records(ledger, *, active_only=False):
    """Return workspace withdrawal records with their append-only event history."""
    return ledger.workspace_withdrawals(active_only=active_only)


def active(ledger):
    """Return identities to pass to ``evidence.recheck(..., withdrawn=...)``."""
    return sorted({record["identity"] for record in records(ledger, active_only=True)})
