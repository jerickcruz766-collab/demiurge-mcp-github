import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demiurge.client import ProviderError
from demiurge.drift import (
    CONSULT_MAX_TOKENS,
    DEFAULT_THRESHOLD,
    MAX_ESCALATIONS,
    DriftScore,
    DriftSession,
    maybe_escalate,
    reset_session,
    score,
)
from demiurge.ledger import Ledger


CLEAN = {}
STRONG = {"learning": {"status": "retired", "negative_run": 0}}
GOAL = "Verificar el formulario local."
STEP = "El agente editó un archivo no autorizado."


class RecordingConsult:
    """Fake remote consultation: records the prompt, never touches the network."""

    def __init__(self, text="Revisa el paso y vuelve al objetivo."):
        self.text = text
        self.calls = []
        self.tokens = None

    def __call__(self, prompt, *, max_tokens=CONSULT_MAX_TOKENS):
        self.calls.append(prompt)
        self.tokens = max_tokens
        return {"provider": "fake", "model": "fake-model", "decision": "answered", "ok": True,
                "text": self.text, "input_tokens": 7, "output_tokens": 11, "finish_reason": "stop"}


class RecordingReserve:
    """Fake quota reservation. With a ledger it also writes the attempt, like Ledger.reserve."""

    def __init__(self, error=None, ledger=None):
        self.error = error
        self.ledger = ledger
        self.calls = []

    def __call__(self, provider):
        self.calls.append(provider)
        if self.error is not None:
            raise self.error
        if self.ledger is not None:
            return self.ledger.reserve(provider, remote=True)
        return len(self.calls)


class DriftScoreTests(unittest.TestCase):
    def test_clean_session_scores_zero_and_signal_strong_scores_above_threshold(self):
        clean = score(CLEAN)
        self.assertIsInstance(clean, DriftScore)
        self.assertEqual(clean.value, 0)
        self.assertFalse(clean.exceeded)
        self.assertEqual(clean.signals, ())

        strong = score(STRONG)
        self.assertGreaterEqual(strong.value, DEFAULT_THRESHOLD)
        self.assertTrue(strong.exceeded)
        self.assertEqual(strong.signals, ("learning",))

    def test_each_measured_signal_reaches_the_threshold(self):
        cases = {
            "learning": {"negative_run": 2},
            "discovery": {"losses": 2},
            "cognition": {"discrepancy": 0.20},
            "workflow": {"failure_counts": {"1": 3}},
        }
        for name, signals in cases.items():
            with self.subTest(signal=name):
                result = score({name: signals})
                self.assertTrue(result.exceeded)
                self.assertIn(name, result.signals)

    def test_threshold_is_configurable_and_capped_at_one_hundred(self):
        combined = score({
            "learning": {"status": "retired"},
            "discovery": {"losses": 2},
            "cognition": {"discrepancy": 0.35, "changing": True},
            "workflow": {"failures": 3},
        })
        self.assertEqual(combined.value, 100)
        self.assertTrue(combined.exceeded)
        self.assertFalse(score(STRONG, threshold=100).exceeded)
        self.assertTrue(score(STRONG, threshold=55).exceeded)

    def test_invalid_signals_and_thresholds_raise_value_error_in_spanish(self):
        with self.assertRaisesRegex(ValueError, "umbral"):
            score({}, threshold=101)
        with self.assertRaisesRegex(ValueError, "desconocida"):
            score({"inventada": True})
        with self.assertRaisesRegex(ValueError, "entero entre 0 y 50"):
            score({"discovery": {"losses": -1}})
        with self.assertRaisesRegex(ValueError, "entre 0 y 1"):
            score({"cognition": {"discrepancy": 1.5}})
        with self.assertRaisesRegex(ValueError, "learning"):
            score({"learning": {"status": "muerto"}})


class MaybeEscalateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name))
        reset_session()

    def test_clean_session_does_not_escalate_or_spend_tokens(self):
        consult = RecordingConsult()
        reserve = RecordingReserve()
        result = maybe_escalate(CLEAN, quota_reserve=reserve, consult=consult, provider="fake",
                                step_summary=STEP, authorized_goal=GOAL, environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertEqual(result["score"], 0)
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "aligned")
        self.assertEqual(result["external_requests"], 0)
        self.assertEqual(consult.calls, [])
        self.assertEqual(reserve.calls, [])

    def test_strong_signal_escalates_once_with_bounded_consultation(self):
        consult = RecordingConsult()
        reserve = RecordingReserve(ledger=self.ledger)
        session = DriftSession()
        result = maybe_escalate(STRONG, quota_reserve=reserve, consult=consult, provider="fake",
                                step_summary=STEP, authorized_goal=GOAL, session=session,
                                ledger=self.ledger, environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertGreaterEqual(result["score"], DEFAULT_THRESHOLD)
        self.assertTrue(result["escalated"])
        self.assertEqual(result["reason"], "escalated")
        self.assertEqual(result["advice"], "Revisa el paso y vuelve al objetivo.")
        self.assertEqual(result["external_requests"], 1)
        self.assertEqual(result["session_escalations"], 1)
        self.assertEqual(consult.tokens, CONSULT_MAX_TOKENS)
        self.assertIn("Verificar el formulario", consult.calls[0])
        self.assertEqual(reserve.calls, ["fake"])
        # The ledger counted the reservation and the reported tokens.
        today = self.ledger.status()["today"]
        self.assertEqual(today[0]["provider"], "fake")
        self.assertEqual(today[0]["reported_output_tokens"], 11)

    def test_session_is_capped_at_three_escalations(self):
        consult = RecordingConsult()
        reserve = RecordingReserve()
        session = DriftSession()
        results = [maybe_escalate(STRONG, quota_reserve=reserve, consult=consult, provider="fake",
                                  step_summary=STEP, authorized_goal=GOAL, session=session,
                                  environ={"DEMIURGE_DRIFT_ON": "1"})
                   for _ in range(MAX_ESCALATIONS + 1)]
        self.assertEqual([item["escalated"] for item in results], [True, True, True, False])
        self.assertEqual(results[-1]["reason"], "session_limit")
        self.assertEqual(results[-1]["external_requests"], 0)
        self.assertEqual(session.escalations, MAX_ESCALATIONS)
        self.assertEqual(len(consult.calls), MAX_ESCALATIONS)
        self.assertEqual(len(reserve.calls), MAX_ESCALATIONS)

    def test_opt_in_disabled_never_escalates(self):
        consult = RecordingConsult()
        reserve = RecordingReserve()
        for environ in ({}, {"DEMIURGE_DRIFT_ON": "0"}):
            with self.subTest(environ=environ):
                result = maybe_escalate(STRONG, quota_reserve=reserve, consult=consult, provider="fake",
                                        step_summary=STEP, authorized_goal=GOAL, environ=environ)
                self.assertTrue(result["exceeded"])
                self.assertFalse(result["escalated"])
                self.assertEqual(result["reason"], "disabled")
                self.assertEqual(result["external_requests"], 0)
        self.assertEqual(consult.calls, [])
        self.assertEqual(reserve.calls, [])

    def test_insufficient_quota_reports_without_calling_the_provider(self):
        consult = RecordingConsult()
        reserve = RecordingReserve(ProviderError("Se alcanzó el límite local de Demiurge.", 429,
                                                 reason="local_quota"))
        result = maybe_escalate(STRONG, quota_reserve=reserve, consult=consult, provider="fake",
                                step_summary=STEP, authorized_goal=GOAL,
                                environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "local_quota")
        self.assertIn("límite local", result["message"])
        self.assertEqual(result["external_requests"], 0)
        self.assertEqual(consult.calls, [])
        self.assertEqual(self.ledger.status()["today"], [])

    def test_provider_failure_is_reported_and_counted(self):
        def consult(prompt, *, max_tokens=CONSULT_MAX_TOKENS):
            raise ProviderError("El proveedor no respondió.", 503, reason="provider_pause")

        reserve = RecordingReserve(ledger=self.ledger)
        result = maybe_escalate(STRONG, quota_reserve=reserve, consult=consult, provider="fake",
                                step_summary=STEP, authorized_goal=GOAL, ledger=self.ledger,
                                environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "consult_failed")
        self.assertEqual(result["external_requests"], 1)
        self.assertEqual(self.ledger.status()["today"][0]["failed"], 1)

    def test_default_ledger_reservation_counts_against_local_quota(self):
        reserve_calls = []

        def fake_reserve(provider):
            reserve_calls.append(provider)
            return self.ledger.reserve(provider, remote=True)

        consult = RecordingConsult()
        with patch.dict("os.environ", {"DEMIURGE_DRIFT_ON": "1"}):
            result = maybe_escalate(STRONG, quota_reserve=fake_reserve, consult=consult, provider="fake",
                                    step_summary=STEP, authorized_goal=GOAL, ledger=self.ledger)
        self.assertTrue(result["escalated"])
        self.assertEqual(self.ledger.status()["today"][0]["attempts"], 1)
        self.assertEqual(reserve_calls, ["fake"])

    def test_invalid_prompt_does_not_reserve_quota_or_count(self):
        reserve = RecordingReserve()
        session = DriftSession()
        with self.assertRaisesRegex(ValueError, "paso observado"):
            maybe_escalate(STRONG, quota_reserve=reserve, consult=RecordingConsult(), provider="fake",
                           session=session, environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertEqual(reserve.calls, [])
        self.assertEqual(session.escalations, 0)

    def test_empty_advice_is_reported_as_failure_and_stays_counted(self):
        reserve = RecordingReserve(ledger=self.ledger)
        session = DriftSession()
        result = maybe_escalate(STRONG, quota_reserve=reserve, consult=RecordingConsult(text=""),
                                provider="fake", step_summary=STEP, authorized_goal=GOAL,
                                session=session, ledger=self.ledger,
                                environ={"DEMIURGE_DRIFT_ON": "1"})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "consult_failed")
        self.assertEqual(result["external_requests"], 1)
        self.assertEqual(session.escalations, 1)
        self.assertEqual(self.ledger.status()["today"][0]["failed"], 1)


if __name__ == "__main__":
    unittest.main()
