"""Tests for the optional swarm escalation (spec 003, T206)."""

import unittest

from demiurge.swarm import MAX_ESCALATIONS, Board

GOAL = "publicar la web"


def board() -> Board:
    return Board(GOAL, ("revisor",))


class EscalationTests(unittest.TestCase):
    def test_disabled_by_default_and_never_calls(self):
        calls = []
        def consult(prompt, *, max_tokens=512, provider=""):
            calls.append(prompt)
            return "no deberia llamarse"
        result = board().escalate(authorized_goal=GOAL, prompt="revisa", consult=consult,
                                  provider="nvidia", environ={})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "disabled")
        self.assertEqual(result["external_requests"], 0)
        self.assertEqual(calls, [])

    def test_requires_the_authorized_goal(self):
        calls = []
        def consult(prompt, *, max_tokens=512, provider=""):
            calls.append(prompt)
            return "x"
        result = board().escalate(authorized_goal="otra cosa", prompt="revisa", consult=consult,
                                  provider="nvidia", environ={"DEMIURGE_SWARM_ON": "1"})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "not_authorized")
        self.assertEqual(calls, [])

    def test_escalates_with_bounded_tokens_when_opted_in(self):
        seen = {}
        def consult(prompt, *, max_tokens=512, provider=""):
            seen.update(prompt=prompt, max_tokens=max_tokens, provider=provider)
            return "Ajusta el enlace roto."
        result = board().escalate(authorized_goal=GOAL, prompt="revisa el enlace",
                                  consult=consult, provider="nvidia",
                                  environ={"DEMIURGE_SWARM_ON": "1"})
        self.assertTrue(result["escalated"])
        self.assertEqual(result["reason"], "escalated")
        self.assertEqual(seen["max_tokens"], 512)
        self.assertEqual(seen["provider"], "nvidia")
        self.assertEqual(result["external_requests"], 1)

    def test_caps_escalations_per_board(self):
        def consult(prompt, *, max_tokens=512, provider=""):
            return "ok"
        b = board()
        reasons = [b.escalate(authorized_goal=GOAL, prompt="p", consult=consult, provider="nvidia",
                              environ={"DEMIURGE_SWARM_ON": "1"})["reason"]
                   for _ in range(MAX_ESCALATIONS + 1)]
        self.assertEqual(reasons, ["escalated"] * MAX_ESCALATIONS + ["quota"])
        self.assertEqual(b.escalations, MAX_ESCALATIONS)

    def test_quota_failure_keeps_the_board_open(self):
        def consult(prompt, *, max_tokens=512, provider=""):
            raise ValueError("sin cuota local")
        b = board()
        result = b.escalate(authorized_goal=GOAL, prompt="p", consult=consult, provider="nvidia",
                            environ={"DEMIURGE_SWARM_ON": "1"})
        self.assertFalse(result["escalated"])
        self.assertEqual(result["reason"], "quota")
        self.assertEqual(b.status, "open")

    def test_invalid_prompt_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "consulta"):
            board().escalate(authorized_goal=GOAL, prompt="", consult=lambda *a, **k: "x",
                             provider="nvidia", environ={"DEMIURGE_SWARM_ON": "1"})


if __name__ == "__main__":
    unittest.main()
