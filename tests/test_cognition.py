import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server


PROJECT = "local-demo"
CONTEXT = "versiones-y-formatos"
PAIRS = [([f"modelo-{model}", f"formato-{form}"], model == form)
         for model in (1, 2) for form in (1, 2)]


class CognitionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.server = create_server(Ledger(self.path))

    async def call(self, tool, **arguments):
        _, result = await self.server.call_tool(tool, arguments)
        return result

    async def memory(self, context=CONTEXT, project=PROJECT, **fields):
        return await self.call("brain_memory", project=project, context=context, **fields)

    async def observe(self, index, cues, present, **scope):
        return await self.memory(**scope, observed={"name": f"episodio-{index}", "cues": cues,
                                 "results": [{"name": "resultado", "present": present}]})

    async def learn(self):
        for index, (cues, result) in enumerate(PAIRS * 5):
            await self.observe(index, cues, result)

    async def test_learns_combinations_and_predicts_before_outcomes(self):
        await self.learn()
        self.server = create_server(Ledger(self.path))
        trial_cues, expected = PAIRS[1]
        recalled = await self.memory(cues=trial_cues)
        forecast = recalled["predictions"][0]
        self.assertEqual(forecast["cue"], "formato-2+modelo-1")
        self.assertLess(forecast["probability"], 0.25)
        self.assertGreaterEqual(forecast["cases"], 5)
        self.assertEqual(recalled["episodes"], 20)
        self.assertEqual(recalled["consolidations"], 5)
        self.assertLess(recalled["mean_prediction_error"], recalled["baseline_prediction_error"])
        self.assertEqual(recalled["next_test"]["keep"], ["modelo-1"])
        after = await self.observe(20, trial_cues, expected)
        self.assertEqual(after["observation"]["before"][0], forecast)
        self.assertEqual(after["related"][0]["episode"], "episodio-20")

    async def test_contradiction_revises_prediction_while_replay_preserves_another_memory(self):
        await self.learn()
        changing, untouched = PAIRS[0][0], PAIRS[-1][0]
        self.assertGreater((await self.memory(cues=changing))["predictions"][0]["probability"], 0.75)
        for index in range(20, 24):
            final = await self.observe(index, changing, False)
        self.assertLess(final["predictions"][0]["probability"], 0.5)
        self.assertEqual(final["consolidations"], 6)
        self.assertTrue(final["replayed"])
        self.assertGreater((await self.memory(cues=untouched))["predictions"][0]["probability"], 0.75)

    async def test_analogies_are_unconfirmed_and_project_scope_and_pause_hold(self):
        await self.learn()
        other = await self.memory(context="otro-contexto", cues=PAIRS[1][0])
        self.assertEqual(other["predictions"], [])
        self.assertTrue(other["analogies"][0]["needs_local_test"])
        self.assertEqual(other["episodes"], 0)
        unrelated = await self.memory(project="proyecto-aparte", context="otro-contexto", cues=PAIRS[1][0])
        self.assertEqual(unrelated["analogies"], [])
        await self.call("learning_memory", project=PROJECT, operation="pause")
        paused = await self.observe(20, PAIRS[0][0], False)
        self.assertEqual(paused["status"], "paused")
        await self.call("learning_memory", project=PROJECT, operation="resume")
        self.assertEqual((await self.memory())["episodes"], 20)

    async def test_workflow_and_diagnostics_feed_memory_automatically_and_idempotently(self):
        spec = await self.call("development_workflow", name="tarea-demo", operation="specify", specification={
            "goal": "Verificar datos", "learning_project": PROJECT,
            "requirements": [{"behavior": "Se conservan", "check": "Comprobar tras recarga"}],
        })
        plan = await self.call("development_workflow", name="tarea-demo", operation="plan", revision=spec["revision"],
                               plan={"approach": "Verificar", "tasks": [{"requirements": [1], "title": "Recargar",
                                     "learning_context": CONTEXT, "memory_cues": ["datos"]}]})
        report = {"task": 1, "outcome": "passed", "evidence": "Se conservó la entrada de prueba."}
        verified = await self.call("development_workflow", name="tarea-demo", operation="verify",
                                   revision=plan["revision"], result=report)
        repeat = await self.call("development_workflow", name="tarea-demo", operation="verify",
                                 revision=verified["revision"], result=report)
        self.assertEqual(verified["revision"], repeat["revision"])
        self.assertEqual((await self.memory(cues=["datos"]))["related"][0]["source"], "workflow")
        sample = {"name": "diagnostico-demo", "signals": ["datos"], "expected_passed": False,
                  "checks": [{"name": "recarga", "passed": False, "cost": 2},
                             {"name": "visual", "passed": True, "cost": 3}]}
        for _ in range(2):
            await self.call("discover_checks", project=PROJECT, context=CONTEXT, observed=sample)
        memory = await self.memory(cues=["datos"])
        self.assertEqual(memory["episodes"], 2)
        self.assertEqual([item["source"] for item in memory["related"]], ["diagnostic", "workflow"])
        with self.assertRaisesRegex(ToolError, "ya se registró"):
            await self.observe(1, ["datos"], True)
            await self.observe(1, ["datos"], False)
        self.assertEqual((await self.memory())["episodes"], 3)
        _, usage = await self.server.call_tool("usage_status", {})
        self.assertFalse(usage["today"])
