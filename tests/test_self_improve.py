"""Tests for the self-improvement loop (spec 002, P1): proposer -> executor -> gate."""

import tempfile
import unittest
from pathlib import Path

from demiurge.fixtures import Fixture, FixtureCase, register_fixture
from demiurge.ledger import Ledger
from demiurge.self_improve import Artifact, mutate_payload, run_cycle


def verification_fixture() -> Fixture:
    # Ten cases: five real failures (content without "ok") and five healthy contents. The baseline
    # checks for "marca esperada" and flags every healthy case (false positive), so the "ok" marker
    # improves all ten cases. Ten cases also satisfy the gate's five-pair significance floor.
    cases = tuple(
        [FixtureCase(f"fallo-{i}", 1.0, 0.0,
                     {"content": f"respuesta incompleta {i}", "expected_outcome": "failed", "max_cost": 10})
         for i in range(1, 6)]
        + [FixtureCase(f"sano-{i}", 1.0, 0.0,
                       {"content": f"todo ok {i}", "expected_outcome": "passed", "max_cost": 10})
           for i in range(1, 6)]
    )
    return register_fixture("verification_strategy", "web", cases, fixture_id="verificacion-demo",
                            holdout=True)


GOOD_CHECKS = [{"kind": "contains_text", "text": "ok"}]
BAD_CHECKS = [{"kind": "contains_text", "text": "marca esperada"}]
GOOD_PROPOSER_CALLS = []


def good_proposer(artifact, failures):
    GOOD_PROPOSER_CALLS.append(len(failures))
    return {"checks": GOOD_CHECKS}


def bad_proposer(artifact, failures):
    # Re-submitting the baseline check is a no-op candidate: the gate must reject it.
    return {"checks": BAD_CHECKS}


class SelfImproveLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name))
        self.fixture = verification_fixture()

    def tearDown(self):
        self.tmp.cleanup()

    def test_accepted_improvement_is_deployed_and_audited(self):
        artifact = Artifact("verification_strategy", {"checks": BAD_CHECKS})
        result = run_cycle(self.ledger, "p", self.fixture, artifact, proposer=good_proposer)
        self.assertTrue(result.accepted, result.as_dict())
        self.assertEqual(result.candidate["web"], [1.0] * 10)
        with self.ledger.connect() as db:
            gates = db.execute("SELECT accepted FROM self_improve_gate WHERE project='p'").fetchall()
            artifacts = db.execute(
                "SELECT digest, parent_digest FROM self_improve_artifacts WHERE project='p'"
            ).fetchall()
        self.assertEqual(gates, [(1,)])
        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0][1], artifact.digest())

    def test_decoy_is_rejected_and_audited(self):
        artifact = Artifact("verification_strategy", {"checks": BAD_CHECKS})
        result = run_cycle(self.ledger, "p", self.fixture, artifact, proposer=bad_proposer)
        self.assertFalse(result.accepted)
        self.assertIn(result.reason,
                      {"not_significant", "average_below_margin", "category_below_tolerance"})
        with self.ledger.connect() as db:
            gates = db.execute("SELECT accepted FROM self_improve_gate WHERE project='p'").fetchall()
        self.assertEqual(gates, [(0,)])

    def test_proposer_sees_the_public_failures_not_the_holdout(self):
        artifact = Artifact("verification_strategy", {"checks": BAD_CHECKS})
        GOOD_PROPOSER_CALLS.clear()
        run_cycle(self.ledger, "p", self.fixture, artifact, proposer=good_proposer)
        # The baseline flags the five healthy cases (false positives): those are the failures the
        # proposer sees, and it never sees the holdout expected values.
        self.assertEqual(GOOD_PROPOSER_CALLS, [5])

    def test_budget_is_spent_and_blocks_after_limit(self):
        artifact = Artifact("verification_strategy", {"checks": BAD_CHECKS})
        ledger = Ledger(Path(self.tmp.name) / "budget")
        for _ in range(3):
            run_cycle(ledger, "p", self.fixture, artifact, proposer=good_proposer,
                      budget_mutations=1, budget_generations=3)
        self.assertFalse(ledger.self_improve_budget("p", mutations_per_generation=1,
                                                    generations_per_day=3)["can_mutate"])
        with self.assertRaisesRegex(ValueError, "Presupuesto"):
            run_cycle(ledger, "p", self.fixture, artifact, proposer=good_proposer,
                      budget_mutations=1, budget_generations=3)

    def test_unknown_artifact_kind_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "desconocido"):
            mutate_payload(Artifact("inventado", {}), [])


if __name__ == "__main__":
    unittest.main()
