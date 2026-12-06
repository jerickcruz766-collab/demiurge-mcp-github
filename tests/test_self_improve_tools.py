"""Tests for the self-improvement MCP tools (spec 002, T105)."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server


class SelfImproveToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name))
        self.server = create_server(self.ledger)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, **arguments):
        arguments.setdefault("project", "test")
        async def run():
            return await self.server.call_tool(name, arguments)
        result = asyncio.run(run())
        # FastMCP returns (content, structured) or a list in this version; normalize to the dict.
        if isinstance(result, tuple):
            _, structured = result
            return structured
        return result

    def test_tools_are_registered(self):
        async def names():
            return {tool.name for tool in await self.server.list_tools()}
        registered = asyncio.run(names())
        for name in ("acceptance_check", "drift_score", "drift_escalate", "drift_report"):
            self.assertIn(name, registered)

    def test_acceptance_check_accepts_a_real_improvement(self):
        out = self.call(
            "acceptance_check",
            candidate={"checks": [0.8, 0.9, 0.7, 0.9, 0.8, 0.9]},
            baseline={"checks": [0.4, 0.5, 0.3, 0.6, 0.4, 0.5]},
            anchor={"checks": 0.4},
        )
        self.assertTrue(out["accepted"])
        self.assertEqual(out["reason"], "accepted")
        with self.ledger.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM self_improve_gate").fetchone()[0], 1)

    def test_acceptance_check_rejects_a_decoy_and_audits_it(self):
        out = self.call(
            "acceptance_check",
            candidate={"checks": [0.5] * 6},
            baseline={"checks": [0.5] * 6},
            anchor={"checks": 0.5},
        )
        self.assertFalse(out["accepted"])
        with self.ledger.connect() as db:
            accepted = db.execute("SELECT accepted FROM self_improve_gate").fetchone()[0]
        self.assertEqual(accepted, 0)

    def test_drift_score_is_zero_on_clean_session(self):
        out = self.call("drift_score", signals={}, threshold=55)
        self.assertEqual(out["score"], 0)
        self.assertFalse(out["exceeded"])

    def test_drift_score_exceeds_on_strong_signal(self):
        out = self.call("drift_score", signals={"learning": {"status": "retired"}}, threshold=55)
        self.assertGreaterEqual(out["score"], 55)
        self.assertTrue(out["exceeded"])
        with self.ledger.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM drift_events").fetchone()[0], 1)

    def test_drift_escalate_does_nothing_without_opt_in(self):
        out = self.call(
            "drift_escalate",
            signals={"learning": {"status": "retired"}},
            threshold=55,
            provider="amd",
            prompt="Revisa el paso",
            step_summary="paso",
            authorized_goal="revisar",
        )
        self.assertFalse(out["escalated"])
        self.assertEqual(out["reason"], "disabled")

    def test_drift_report_returns_measured_events(self):
        self.call("drift_score", signals={"workflow": {"failures": 3}}, threshold=55)
        out = self.call("drift_report", limit=10)
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["events"][0]["signals"])


if __name__ == "__main__":
    unittest.main()
