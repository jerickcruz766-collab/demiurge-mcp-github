"""Tests for the self-improvement persistence and budget tables (spec 002, T104)."""

import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger


class SelfImproveLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_artifact_roundtrip_and_digest_idempotency(self):
        self.ledger.save_self_improve_artifact("p", "diagnostic_policy", "d1", {"order": ["a"]}, "d0")
        self.ledger.save_self_improve_artifact("p", "diagnostic_policy", "d1", {"order": ["b"]})
        rows = self.ledger.self_improve_artifacts("p", "diagnostic_policy")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"], {"order": ["b"]})

    def test_fixture_holdout_flag(self):
        self.ledger.save_self_improve_fixture("p", "f1", "verification_strategy", "d1",
                                             {"cases": []}, holdout=True)
        self.ledger.save_self_improve_fixture("p", "f2", "verification_strategy", "d2",
                                             {"cases": []}, holdout=False)
        rows = self.ledger.self_improve_fixtures("p", "verification_strategy")
        self.assertEqual([row["id"] for row in rows], ["f1", "f2"])
        self.assertTrue(rows[0]["holdout"])
        self.assertFalse(rows[1]["holdout"])

    def test_budget_starts_available_and_advances_generation(self):
        self.assertTrue(self.ledger.self_improve_budget("p")["can_mutate"])
        for _ in range(8):
            self.ledger.spend_self_improve_mutation("p")
        budget = self.ledger.self_improve_budget("p")
        self.assertEqual((budget["generation"], budget["mutations"]), (1, 0))
        self.assertTrue(budget["can_mutate"])

    def test_budget_stops_after_daily_generations(self):
        for _ in range(8 * 3):
            self.ledger.spend_self_improve_mutation("p")
        budget = self.ledger.self_improve_budget("p")
        self.assertEqual(budget["generation"], 3)
        self.assertFalse(budget["can_mutate"])

    def test_gate_audit_row_is_stored(self):
        self.ledger.record_self_improve_gate(
            "p", "diagnostic_policy", "cand", "base", False, "category_below_tolerance",
            {"accepted": False, "reason": "category_below_tolerance"},
        )
        with self.ledger.connect() as db:
            row = db.execute(
                "SELECT accepted, reason FROM self_improve_gate WHERE project='p'"
            ).fetchone()
        self.assertEqual(row, (0, "category_below_tolerance"))

    def test_drift_audit_roundtrip(self):
        self.ledger.record_drift("p", "step-1", 72, 55, True, {"learning": "retired"})
        events = self.ledger.drift_events("p")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["score"], 72)
        self.assertTrue(events[0]["escalated"])
        self.assertEqual(events[0]["signals"], {"learning": "retired"})


if __name__ == "__main__":
    unittest.main()
