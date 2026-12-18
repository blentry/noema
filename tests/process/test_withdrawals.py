"""Workspace withdrawals are explicit, durable and reversible."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from noema import withdrawals
from noema.ledger import Ledger


class WithdrawalTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.ledger = Ledger(self.root / "project-a", self.workspace)
        self.other = Ledger(self.root / "project-b", self.workspace)

    def test_withdrawal_is_workspace_wide_idempotent_and_audited(self):
        first = withdrawals.withdraw(self.ledger, "urn:test:calibration", reason="Source corrected")
        repeated = withdrawals.withdraw(self.other, "urn:test:calibration", reason="Source corrected")
        self.assertEqual(first["id"], repeated["id"])
        self.assertEqual(withdrawals.active(self.other), ["urn:test:calibration"])
        self.assertEqual(len(withdrawals.records(self.ledger)), 1)
        self.assertEqual(withdrawals.records(self.ledger)[0]["events"][0]["action"], "withdraw")
        with self.assertRaises(ValueError):
            withdrawals.withdraw(self.other, "urn:test:calibration", reason="Different reason")

    def test_concurrent_identical_withdrawals_create_one_record_and_event(self):
        ledgers = [self.ledger, self.other] * 4
        with ThreadPoolExecutor(max_workers=8) as executor:
            rows = list(executor.map(
                lambda ledger: withdrawals.withdraw(ledger, "urn:test:concurrent", reason="One cause"),
                ledgers,
            ))
        self.assertEqual(len({row["id"] for row in rows}), 1)
        records = withdrawals.records(self.ledger)
        self.assertEqual(len(records), 1)
        self.assertEqual(len(records[0]["events"]), 1)

    def test_restore_is_idempotent_and_keeps_both_audit_events(self):
        withdrawn = withdrawals.withdraw(self.ledger, "sha256:" + "a" * 64,
                                         reason="Invalid file")
        restored = withdrawals.restore(self.other, withdrawn["id"], reason="Replacement verified")
        repeated = withdrawals.restore(self.ledger, withdrawn["id"], reason="Replacement verified")
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(repeated["restored_at"], restored["restored_at"])
        self.assertEqual(withdrawals.active(self.ledger), [])
        events = withdrawals.records(self.ledger)[0]["events"]
        self.assertEqual([event["action"] for event in events], ["withdraw", "restore"])
        with self.assertRaises(ValueError):
            withdrawals.restore(self.ledger, withdrawn["id"], reason="Changed reason")
        again = withdrawals.withdraw(self.ledger, withdrawn["identity"], reason="Reopened cause")
        self.assertNotEqual(again["id"], withdrawn["id"])
        self.assertEqual(withdrawals.active(self.ledger), [withdrawn["identity"]])

    def test_audit_events_and_identity_fields_cannot_be_rewritten_or_deleted(self):
        item = withdrawals.withdraw(self.ledger, "urn:test:immutable", reason="Original")
        event = withdrawals.records(self.ledger)[0]["events"][0]
        with self.assertRaises(sqlite3.IntegrityError):
            with self.ledger.atomic() as db:
                db.execute("UPDATE workspace.withdrawal_events SET reason = 'changed' WHERE id = ?",
                           (event["id"],))
        with self.assertRaises(sqlite3.IntegrityError):
            with self.ledger.atomic() as db:
                db.execute("DELETE FROM workspace.withdrawal_events WHERE id = ?", (event["id"],))
        with self.assertRaises(sqlite3.IntegrityError):
            with self.ledger.atomic() as db:
                db.execute("UPDATE workspace.withdrawals SET identity = 'urn:test:changed' WHERE id = ?",
                           (item["id"],))
        self.assertEqual(withdrawals.active(self.ledger), ["urn:test:immutable"])

    def test_unknown_restore_and_invalid_inputs_are_rejected(self):
        with self.assertRaises(KeyError):
            withdrawals.restore(self.ledger, "urn:noema:withdrawal:missing", reason="No record")
        for identity, reason in (("", "reason"), ("urn:test:x", " ")):
            with self.subTest(identity=identity, reason=reason), self.assertRaises(ValueError):
                withdrawals.withdraw(self.ledger, identity, reason=reason)

    def test_withdrawals_are_isolated_between_workspaces(self):
        item = withdrawals.withdraw(self.ledger, "urn:test:source", reason="Withdraw")
        isolated = Ledger(self.root / "isolated-project", self.root / "other-workspace")
        self.assertEqual(withdrawals.records(isolated), [])
        self.assertEqual(withdrawals.active(isolated), [])
        self.assertEqual(withdrawals.records(self.ledger)[0]["id"], item["id"])

    def test_workspace_state_is_durable_after_ledger_reopen(self):
        item = withdrawals.withdraw(self.ledger, "urn:test:durable", reason="Invalid source")
        reopened = Ledger(self.root / "project-c", self.workspace)
        self.assertEqual(withdrawals.active(reopened), ["urn:test:durable"])
        self.assertEqual(withdrawals.records(reopened)[0]["id"], item["id"])
