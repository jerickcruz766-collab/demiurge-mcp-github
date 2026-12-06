"""Tests for swarm coordination, stop conditions and the inhibitory verifier (T203-T205)."""

import tempfile
import unittest
from pathlib import Path

from demiurge.acceptance import accept
from demiurge.fixtures import FixtureCase, evaluate_candidate, register_fixture
from demiurge.swarm import Board


def verification_fixture(holdout: bool = True):
    cases = tuple(
        [FixtureCase(f"fallo-{i}", 1.0, 0.0,
                     {"content": f"incompleto {i}", "expected_outcome": "failed", "max_cost": 10})
         for i in range(1, 6)]
        + [FixtureCase(f"sano-{i}", 1.0, 0.0,
                       {"content": f"todo ok {i}", "expected_outcome": "passed", "max_cost": 10})
           for i in range(1, 6)]
    )
    return register_fixture("verification_strategy", "web", cases, fixture_id="swarm-demo",
                            holdout=holdout)


GOOD = {"checks": [{"kind": "contains_text", "text": "ok"}]}
BAD = {"checks": [{"kind": "contains_text", "text": "marca esperada"}]}


class StepTests(unittest.TestCase):
    def test_budget_stop_on_second_step(self):
        board = Board("objetivo", ("revisor",), budget_turns=1)
        board.neurons["revisor"].activation = 1.0
        first = board.step()
        self.assertNotEqual(first["stop_reason"], "budget")
        second = board.step()
        self.assertEqual(second["stop_reason"], "budget")
        self.assertEqual(board.status, "stopped")

    def test_stopped_board_rejects_new_step(self):
        board = Board("objetivo", ("revisor",), budget_turns=1)
        first = board.step()
        if board.status == "open":
            self.assertEqual(board.step()["stop_reason"], "budget")
        self.assertNotEqual(board.status, "open")
        with self.assertRaisesRegex(ValueError, "detenido"):
            board.step()

    def test_dispatch_when_hot(self):
        board = Board("objetivo", ("revisor", "docs"))
        board.neurons["revisor"].activation = 1.0
        board.neurons["docs"].activation = 1.0
        result = board.step()
        self.assertEqual(result["decision"], "dispatch")
        self.assertLessEqual(len(result["dispatched"]), 3)
        self.assertEqual(result["turn"], 1)

    def test_decline_without_new_signals(self):
        board = Board("objetivo", ("revisor",))
        first = board.step()
        self.assertEqual(first["decision"], "stop")
        self.assertIn(first["stop_reason"], {"no_new_signals", "open"})


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.fixture = verification_fixture()
        self.baseline = evaluate_candidate(BAD, self.fixture).scores[self.fixture.category]

    def test_gate_accepts_a_real_improvement(self):
        board = Board("objetivo", ("revisor",))
        verdict = board.verify(self.fixture, GOOD, accept=accept, evaluate=evaluate_candidate,
                               baseline=self.baseline)
        self.assertTrue(verdict["accepted"])
        self.assertEqual(board.status, "accepted")
        self.assertEqual(board.stop_reason, "gate_accepted")

    def test_gate_rejects_and_inhibits_workers(self):
        board = Board("objetivo", ("revisor",))
        board.neurons["revisor"].activation = 1.0
        verdict = board.verify(self.fixture, BAD, accept=accept, evaluate=evaluate_candidate,
                               baseline=self.baseline)
        self.assertFalse(verdict["accepted"])
        self.assertEqual(board.status, "rejected")
        self.assertEqual(board.stop_reason, "gate_rejected")
        self.assertEqual(board.neurons["verificador"].activation, 1.0)
        self.assertAlmostEqual(board.neurons["revisor"].activation, 0.5)

    def test_insufficient_evidence_does_not_accept(self):
        small = verification_fixture(holdout=True)
        # A fixture with fewer than five cases cannot pass the gate.
        tiny = register_fixture("verification_strategy", "web", tuple(
            FixtureCase(f"f{i}", 1.0, 0.0, {"content": f"x{i}", "expected_outcome": "failed", "max_cost": 10})
            for i in range(3)), fixture_id="tiny", holdout=True)
        board = Board("objetivo", ("revisor",))
        verdict = board.verify(tiny, GOOD, accept=accept, evaluate=evaluate_candidate,
                               baseline=[0.0, 0.0, 1.0])
        self.assertFalse(verdict["accepted"])
        self.assertEqual(verdict["reason"], "insufficient_evidence")
        self.assertEqual(board.status, "open")

    def test_verify_requires_baseline(self):
        board = Board("objetivo", ("revisor",))
        with self.assertRaisesRegex(ValueError, "base"):
            board.verify(self.fixture, GOOD, accept=accept, evaluate=evaluate_candidate)


if __name__ == "__main__":
    unittest.main()
