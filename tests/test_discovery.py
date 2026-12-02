import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server


PROJECT = "sitio-demo"
CONTEXT = "pruebas-interfaz"
BASELINE = ["visual", "teclado", "recarga"]
HYPOTHESIS = {
    "claim": "Separar los datos de la vista ayuda a encontrar fallos de actualización.",
    "method": "Compara primero los datos antes y después de recargar, luego verifica el texto visible.",
    "test": "Mide los intentos de ambos recorridos en tres flujos nuevos.",
    "falsifier": "La comparación falla si pasa por alto un dato que la guía base detecta.",
}


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.server = create_server(Ledger(self.directory))

    async def call(self, tool, **arguments):
        _, result = await self.server.call_tool(tool, arguments)
        return result

    async def discover(self, **arguments):
        return await self.call("discover_checks", project=PROJECT, context=CONTEXT, **arguments)

    async def observe(self, number, failed, signals):
        return await self.discover(observed={
            "name": f"caso-{number}", "signals": signals, "expected_passed": failed is None,
            "checks": [{"name": check, "passed": check != failed, "cost": cost}
                       for check, cost in zip(BASELINE, [4, 2, 5])],
        })

    async def learn_first_policy(self):
        for i in range(6):
            last = await self.observe(i, "teclado" if i % 2 == 0 else "recarga",
                                      ["solo-teclado"] if i % 2 == 0 else [])
        self.assertEqual(last["status"], "evaluating")
        self.assertEqual(last["pending"]["training_through"], 6)
        self.assertEqual(last["pending"]["policy"]["signal"], "solo-teclado")
        self.assertEqual(last["order"], BASELINE)
        return last

    async def test_generates_conditional_rule_then_relearns_after_drift(self):
        await self.learn_first_policy()
        await self.observe(6, "teclado", ["solo-teclado"])
        await self.observe(7, "recarga", [])
        result = await self.observe(8, "teclado", ["solo-teclado"])
        first = result["active"]
        self.assertEqual(first["holdout_cost"], {"baseline": 23, "control": 23, "candidate": 9})
        self.assertEqual([row["case"] for row in first["validation"]], ["caso-6", "caso-7", "caso-8"])
        self.server = create_server(Ledger(self.directory))
        self.assertEqual((await self.discover(signals=["solo-teclado"]))["order"][0], "teclado")
        self.assertEqual((await self.discover(signals=[]))["order"][0], "recarga")
        planned = await self.plan("flujo-con-descubrimiento")
        self.assertEqual(planned["discovered_diagnostic"], first["policy"])
        self.assertEqual(planned["checks"], ["Recargar y observar la pantalla"])
        self.assertNotIn("discovered_diagnostic", await self.plan("flujo-aparte", context="otro-contexto"))

        await self.observe(9, "visual", ["solo-teclado", "sin-vista"])
        after = await self.observe(10, "visual", ["solo-teclado", "sin-vista"])
        self.assertIsNone(after["active"])
        self.assertEqual(after["order"], BASELINE)
        self.assertEqual(after["history"][-1]["status"], "retired")
        self.assertGreater(after["pending"]["generation"], first["generation"])
        self.assertNotEqual(after["pending"]["policy"], first["policy"])
        await self.observe(11, "visual", ["solo-teclado", "sin-vista"])
        await self.observe(12, "teclado", ["solo-teclado"])
        renewed = await self.observe(13, "recarga", [])
        self.assertIsNotNone(renewed["active"])
        self.assertGreater(renewed["active"]["generation"], first["generation"])
        self.assertLess(renewed["active"]["holdout_cost"]["candidate"], renewed["active"]["holdout_cost"]["baseline"])
        self.assertEqual(renewed["external_requests"], 0)

    async def test_rejects_idea_on_new_cases_and_does_not_double_count_retries(self):
        await self.learn_first_policy()
        recorded = await self.observe(6, None, [])
        retry = await self.observe(6, None, [])
        self.assertEqual(retry, recorded)
        with self.assertRaisesRegex(ToolError, "ya tiene evidencia"):
            await self.observe(6, "visual", [])
        await self.observe(7, None, ["solo-teclado"])
        rejected = await self.observe(8, None, [])
        self.assertIsNone(rejected["active"])
        self.assertEqual(rejected["history"][0]["status"], "rejected")
        self.assertEqual(rejected["cases"], 9)
        with self.assertRaisesRegex(ToolError, "resultado integral"):
            await self.discover(observed={"name": "incoherente", "signals": [], "expected_passed": False,
                                         "checks": [{"name": name, "passed": True, "cost": 1} for name in BASELINE]})

    async def plan(self, name, context=CONTEXT):
        spec = await self.call("development_workflow", name=name, operation="specify", specification={
            "goal": "Investigar causa", "learning_project": PROJECT,
            "requirements": [{"behavior": "La vista se actualiza", "check": "Recargar y observar la pantalla"}],
        })
        return await self.call("development_workflow", name=name, operation="plan", revision=spec["revision"], plan={
            "approach": "Pruebas controladas", "tasks": [{"title": "Verificar", "requirements": [1],
                                                          "learning_context": context}],
        })

    async def verify(self, name, revision, strategy):
        return await self.call("development_workflow", name=name, operation="verify", revision=revision, result={
            "task": 1, "outcome": "passed", "evidence": "La vista reflejó el dato nuevo tras recargar.",
            "comparison": {"strategy": strategy, "attempts": 1, "baseline_outcome": "passed", "baseline_attempts": 3},
        })

    async def test_open_hypotheses_use_new_flows_and_can_generate_descendants(self):
        earlier = await self.plan("plan-anterior")
        proposed = await self.call("research_method", project=PROJECT, context=CONTEXT, hypothesis=HYPOTHESIS)
        key = proposed["idea"]
        self.assertEqual(proposed["models"][key]["cases"], 0)
        self.assertEqual(proposed["next_trial"]["strategy"], key)
        self.assertFalse(key in ("isolate", "checklist", "isolate_checklist"))
        with self.assertRaisesRegex(ToolError, "después de formularla"):
            await self.verify("plan-anterior", earlier["revision"], key)
        other = await self.plan("plan-ajeno", context="otro-contexto")
        with self.assertRaisesRegex(ToolError, "este proyecto y contexto"):
            await self.verify("plan-ajeno", other["revision"], key)
        for i in range(3):
            name = f"plan-posterior-{i}"
            plan = await self.plan(name)
            await self.verify(name, plan["revision"], key)
        advised = await self.plan("plan-nuevo")
        self.assertEqual(advised["learning"]["strategy"], key)
        self.assertIn(HYPOTHESIS["method"], advised["next_step"])
        child = await self.call("research_method", project=PROJECT, context=CONTEXT, hypothesis={
            **HYPOTHESIS, "parent": key, "method": "Compara dos recargas con el mismo dato y otra con un dato nuevo.",
        })
        self.assertNotEqual(child["idea"], key)
        self.assertEqual(child["hypotheses"][child["idea"]]["parent"], key)
        self.assertEqual(child["models"][child["idea"]]["cases"], 0)
