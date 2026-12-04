import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from demiurge.learning import fit
from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server


class LearningTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.ledger = Ledger(self.directory)
        self.server = create_server(self.ledger)

    async def flow(self, name, operation="status", **args):
        _, result = await self.server.call_tool("development_workflow", {"name": name, "operation": operation, **args})
        return result

    async def memory(self, project="demo-web", operation="status", context="teclado"):
        _, result = await self.server.call_tool("learning_memory", {
            "project": project, "operation": operation, "context": context,
        })
        return result

    async def evidence(self, project="demo-web", context="teclado", **fields):
        _, result = await self.server.call_tool("learning_evidence", {
            "project": project, "context": context, **fields,
        })
        return result

    async def start(self, name, project="demo-web", context="teclado"):
        spec = await self.flow(name, "specify", specification={
            "goal": "Probar el formulario", "learning_project": project,
            "requirements": [{"behavior": "Se confirma el envío", "check": "Ver el mensaje enviado"}],
        })
        return await self.flow(name, "plan", revision=spec["revision"], plan={
            "approach": "Probar en una copia local",
            "tasks": [{"title": "Enviar", "requirements": [1], "learning_context": context}],
        })

    async def verify(self, name, revision, outcome="passed", attempts=1, baseline=3, strategy="checklist"):
        return await self.flow(name, "verify", revision=revision, result={
            "task": 1, "outcome": outcome, "evidence": f"Resultado del ensayo local: {outcome}.",
            "comparison": {"strategy": strategy, "attempts": attempts,
                           "baseline_outcome": "passed", "baseline_attempts": baseline},
        })

    async def case(self, name, **options):
        plan = await self.start(name)
        return await self.verify(name, plan["revision"], **options)

    async def test_adapts_after_new_cases_and_survives_restart(self):
        first = await self.case("case-one")
        for _ in range(3):
            duplicate = await self.verify("case-one", first["revision"])
            self.assertEqual(duplicate["revision"], first["revision"])
        await self.case("case-two")
        before = await self.memory()
        self.assertEqual(before["status"], "baseline")
        self.assertEqual(before["models"]["checklist"]["cases"], 2)
        self.assertEqual(before["next_trial"]["strategy"], "checklist")
        await self.case("case-three")
        self.server = create_server(Ledger(self.directory))
        after = await self.start("case-unseen")
        self.assertEqual(after["learning"]["strategy"], "checklist")
        self.assertIn("Anota la entrada", after["next_step"])
        self.assertEqual(after["checks"], ["Ver el mensaje enviado"])
        self.assertEqual(after["learning"]["models"]["checklist"]["update_rate"], 0.75)
        self.assertEqual((await self.start("case-separate", project="another-demo"))["learning"]["status"], "baseline")
        self.assertEqual((await self.start("case-data", context="datos"))["learning"]["status"], "baseline")
        _, usage = await self.server.call_tool("usage_status", {})
        self.assertEqual(usage["enabled_for_mcp"], [])
        self.assertEqual(usage["today"], [])

    async def test_learning_evidence_traces_observations_without_copying_private_evidence(self):
        await self.case("caso-con-evidencia")
        trace = await self.evidence(strategy="checklist")
        item = trace["strategies"][0]
        self.assertEqual(item["observations_total"], 1)
        self.assertEqual(item["observations"][0]["workflow"], "caso-con-evidencia")
        self.assertEqual(item["observations"][0]["reward"], 1)
        self.assertFalse(item["observations"][0]["regression"])
        self.assertFalse(trace["evidence_content_included"])
        self.assertEqual(trace["external_requests"], 0)
        self.assertNotIn("Resultado del ensayo local", str(trace))
        isolated = await self.evidence(project="otro-proyecto")
        self.assertEqual(isolated["strategies"], [])
        isolated_context = await self.evidence(context="otro-contexto")
        self.assertEqual(isolated_context["strategies"], [])

    async def test_learning_evidence_rejects_invalid_limits_and_unknown_strategies(self):
        with self.assertRaisesRegex(ToolError, "límite de observaciones"):
            await self.evidence(limit=0)
        with self.assertRaisesRegex(ToolError, "no existe en este proyecto"):
            await self.evidence(strategy="inventada")

    async def test_learning_evidence_explains_a_hypothesis_and_its_trial(self):
        _, proposed = await self.server.call_tool("research_method", {
            "project": "demo-web", "context": "teclado", "hypothesis": {
                "claim": "Un orden de controles reduce reintentos.",
                "method": "Comprueba primero el foco y luego el envío.",
                "test": "Compara intentos con las mismas pruebas en dos flujos nuevos.",
                "falsifier": "La guía no sirve si aumenta los reintentos.",
            },
        })
        strategy = proposed["idea"]
        await self.case("prueba-hipotesis", strategy=strategy)
        trace = await self.evidence(strategy=strategy)
        item = trace["strategies"][0]
        self.assertEqual(item["kind"], "hypothesis")
        self.assertEqual(item["hypothesis"]["test"], "Compara intentos con las mismas pruebas en dos flujos nuevos.")
        self.assertEqual(item["hypothesis"]["falsifier"], "La guía no sirve si aumenta los reintentos.")
        self.assertEqual(item["observations"][0]["workflow"], "prueba-hipotesis")

    async def test_independent_case_rejects_a_candidate_and_regression_retires_active_strategy(self):
        await self.case("case-one")
        await self.case("case-two")
        await self.case("case-tie", attempts=3)
        self.assertEqual((await self.memory())["status"], "baseline")
        for number in range(4, 7):
            await self.case(f"case-{number}")
        self.assertEqual((await self.memory())["status"], "adapted")
        failed = await self.case("case-regression", outcome="failed")
        after = await self.memory()
        self.assertEqual(after["models"]["checklist"]["status"], "retired")
        self.assertEqual(after["models"]["checklist"]["regressions"], 1)
        self.assertEqual(after["status"], "baseline")
        self.assertNotEqual(after["next_trial"]["strategy"], "checklist")
        duplicate = await self.verify("case-regression", failed["revision"], outcome="failed")
        self.assertEqual(duplicate["revision"], failed["revision"])
        self.assertEqual((await self.memory())["models"]["checklist"]["cases"], 7)
        await self.case("case-rebuild-a")
        await self.case("case-rebuild-b")
        self.assertEqual((await self.memory())["status"], "baseline")
        await self.case("case-rebuild-c")
        self.assertEqual((await self.memory())["status"], "adapted")

    async def test_alternate_learned_strategy_can_replace_a_regression(self):
        for number in range(3):
            await self.case(f"case-simple-{number}", strategy="checklist")
            await self.case(f"case-combined-{number}", strategy="isolate_checklist")
        self.assertEqual((await self.memory())["strategy"], "checklist")
        await self.case("case-regression", outcome="failed", strategy="checklist")
        self.assertEqual((await self.memory())["strategy"], "isolate_checklist")

    async def test_pause_disables_recommendations_and_collection(self):
        self.assertEqual((await self.memory(operation="pause"))["status"], "paused")
        await self.case("case-paused")
        self.server = create_server(Ledger(self.directory))
        self.assertEqual((await self.memory())["status"], "paused")
        resumed = await self.memory(operation="resume")
        self.assertEqual(resumed["models"]["checklist"]["cases"], 0)

    def test_calibration_uses_the_fast_rate_for_consistent_feedback_and_slower_rate_for_noise(self):
        steady = fit([(1, 0)] * 4)
        noisy = fit([(1, 0), (-1, 0)] * 5)
        self.assertEqual(steady["update_rate"], 0.75)
        self.assertEqual(noisy["update_rate"], 0.25)
        self.assertEqual(noisy["status"], "learning")
