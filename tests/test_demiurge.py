import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from demiurge import cli
from demiurge.catalog import PROVIDERS
from demiurge.client import PRACTICE_PROMPT, ProviderError, Reply, ask, select_model
from demiurge.development import Checkpoint, FailedAttempt, plan_task, work_checkpoint
from demiurge.evaluation import USAGE_FIELDS, compare_manifest
from demiurge.ledger import REMOTE_RPM, Ledger, Profile
from demiurge.router import consult, request
from demiurge.workflow import Requirement, Specification, Verification, WorkItem, WorkPlan, project_workflow


class SetupTests(unittest.TestCase):
    def test_all_provider_guides_run_without_touching_the_network(self):
        for provider_id, provider in PROVIDERS.items():
            with self.subTest(provider=provider_id), patch.object(cli, "request") as send:
                output = io.StringIO()
                call = cli.parser().parse_args(["setup", provider_id, "--guide-only"])
                with redirect_stdout(output):
                    call.handler(call)
                self.assertIn(provider.site, output.getvalue())
                send.assert_not_called()

    def test_setup_tests_and_enables_one_provider_with_consent(self):
        call = cli.parser().parse_args(["setup", "openrouter"])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"DEMIURGE_HOME": directory}):
            with (
                patch.object(sys.stdin, "isatty", return_value=True),
                patch.object(cli, "consent", side_effect=[True, True]),
                patch.object(cli, "read_key", return_value="example-secret"),
                patch.object(cli, "save_key") as save,
                patch.object(cli, "request", return_value=Reply("Ejemplo", 20, 10)) as send,
                redirect_stdout(io.StringIO()) as output,
            ):
                call.handler(call)
            self.assertIn("Tokens de salida reportados: 10", output.getvalue())
            self.assertNotIn("example-secret", output.getvalue())
            self.assertEqual(Ledger().profiles()["openrouter"].model, "openrouter/free")
            self.assertEqual(send.call_args.args[3], PRACTICE_PROMPT)
            save.assert_called_once_with(PROVIDERS["openrouter"], "example-secret")
            with Path(directory, "ledger.sqlite3").open("rb") as handle:
                self.assertNotIn(b"example-secret", handle.read())

    def test_declining_remote_send_never_requests_a_key(self):
        call = cli.parser().parse_args(["ask", "groq"])
        with patch.object(cli, "read_key") as key:
            with self.assertRaisesRegex(ProviderError, "--send"):
                call.handler(call)
            key.assert_not_called()

    def test_disabled_openrouter_paid_and_ollama_cloud_models(self):
        for provider, model in (("openrouter", "openai/gpt-oss-20b"), ("ollama", "gpt-oss:120b-cloud")):
            with self.assertRaises(ProviderError):
                select_model(PROVIDERS[provider], model)


class FakeInference(BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.server.received = (self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(size)))
        if self.path == "/rate-limit":
            self.send_error(429, "example-secret")
            return
        body = json.dumps({
            "choices": [{"message": {"content": "Respuesta de prueba"}}],
            "usage": {"prompt_tokens": 24},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeInference)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_text_round_trip_and_missing_usage(self):
        provider = replace(PROVIDERS["groq"], endpoint=f"{self.url}/v1/chat/completions")
        reply = ask(provider, None, PRACTICE_PROMPT, 120, "example-secret")
        self.assertEqual(reply, Reply("Respuesta de prueba", 24, None))
        path, auth, request_body = self.server.received
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer example-secret")
        self.assertEqual(request_body["messages"][0]["content"], PRACTICE_PROMPT)
        self.assertEqual(request_body["max_completion_tokens"], 120)

    def test_429_has_helpful_error_and_excludes_provider_body(self):
        provider = replace(PROVIDERS["groq"], endpoint=f"{self.url}/rate-limit")
        with self.assertRaisesRegex(ProviderError, "429") as result:
            ask(provider, None, PRACTICE_PROMPT, 120, "example-secret")
        self.assertNotIn("example-secret", str(result.exception))

    def test_sdk_runs_mcp_server_and_checks_toolset(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("Install the optional MCP extra to test stdio.")

        script = """
from dataclasses import replace
from demiurge.catalog import PROVIDERS
from demiurge.mcp_server import run
import sys
PROVIDERS['ollama'] = replace(PROVIDERS['ollama'], endpoint=sys.argv[1] + '/mock')
PROVIDERS['groq'] = replace(PROVIDERS['groq'], endpoint=sys.argv[1] + '/rate-limit')
run()
"""

        async def check(directory):
            server = StdioServerParameters(
                command=sys.executable, args=["-c", script, self.url],
                env={"DEMIURGE_HOME": directory, "GROQ_API_KEY": "example-secret"},
            )
            async with stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    listing = await session.list_tools()
                    usage = await session.call_tool("usage_status", {})
                    self.assertTrue({"amd", "nvidia"}.isdisjoint(
                        item["provider"] for item in usage.structuredContent["enabled_for_mcp"]
                    ))
                    self.assertEqual(usage.structuredContent["today"], [])
                    rehearsal = await session.call_tool("provider_guide", {"exercise": "announced"})
                    self.assertEqual(json.loads(rehearsal.content[0].text)["real_requests"], 0)
                    self.assertEqual(
                        {tool.name for tool in listing.tools},
                        {"open_setup", "provider_guide", "usage_status", "consult_oracle", "consult_council",
                         "inspect_visual", "development_guide", "task_checkpoint", "development_workflow",
                         "confirm_delegation", "send_delegation", "learning_memory", "learning_evidence",
                         "research_method", "discover_checks",
                         "brain_memory", "workspace_context", "agent_check", "continue_from_capsule", "agent_export",
                         "acceptance_check", "drift_score", "drift_escalate", "drift_report",
                         "swarm_create", "swarm_post", "swarm_status", "swarm_step",
                         "subagent_prepare", "subagent_submit", "subagent_status",
                         "subagent_cancel", "subagent_undo", "project_profile"},
                    )
                    plan = await session.call_tool("development_guide", {
                        "goal": "Haz una página web con base de datos",
                    })
                    self.assertFalse(plan.isError)
                    self.assertEqual(plan.structuredContent["guide"], "web_data")
                    self.assertEqual(plan.structuredContent["external_requests"], 0)
                    self.assertIn("Flask", plan.structuredContent["approach"])
                    self.assertIn("varias personas", plan.structuredContent["question"])
                    web_test = await session.call_tool("development_guide", {
                        "goal": "Verifica que el formulario de mi web local guarda un registro",
                        "existing_project": True,
                    })
                    self.assertFalse(web_test.isError)
                    self.assertEqual(web_test.structuredContent["guide"], "web_test")
                    self.assertEqual(web_test.structuredContent["external_requests"], 0)
                    self.assertIn("resultado esperas ver", web_test.structuredContent["first_step"])
                    self.assertIn("e4bb5d960d87126ff3b3a8af1a104b7db67560ba",
                                  " ".join(web_test.structuredContent["references"]))
                    blocker = await session.call_tool("development_guide", {
                        "goal": "La web no arranca",
                        "attempts": [
                            {"operation": "arrancar el servidor", "symptom": "falta configuración"},
                            {"operation": "Arrancar el servidor", "symptom": "Falta  configuración"},
                        ],
                    })
                    self.assertFalse(blocker.isError)
                    self.assertTrue(blocker.structuredContent["repeated_failure"])
                    snapshot = {
                        "goal": "Probar el sitio local",
                        "decisions": ["Conservar el framework"],
                        "verified": ["El formulario valida los campos"],
                        "next_step": "Probar la persistencia tras reiniciar",
                    }
                    saved = await session.call_tool("task_checkpoint", {"name": "sitio-demo", "snapshot": snapshot})
                    self.assertEqual(saved.structuredContent["status"], "saved")
                    found = await session.call_tool("task_checkpoint", {"name": "sitio-demo"})
                    self.assertEqual(found.structuredContent["checkpoint"], snapshot)
                    async def workflow(operation, **arguments):
                        reply = await session.call_tool("development_workflow", {
                            "name": "inventario-local", "operation": operation, **arguments,
                        })
                        self.assertFalse(reply.isError, reply.content)
                        return reply.structuredContent

                    spec = await workflow("specify", specification={
                        "goal": "Guardar productos",
                        "requirements": [{"behavior": "Los productos persisten", "check": "Reiniciar y consultar"}],
                    })
                    self.assertEqual(spec["external_requests"], 0)
                    self.assertNotIn("workflow", spec)
                    planned = await workflow("plan", revision=spec["revision"], plan={
                        "approach": "Reutilizar la base SQLite",
                        "tasks": [{"title": "Implementa el guardado", "requirements": [1]}],
                    })
                    review = await workflow("review")
                    self.assertEqual(review["coverage"][0]["tasks"], [1])
                    pending = await workflow("status")
                    self.assertEqual(pending["delegation_suggestion"]["task"], 1)
                    self.assertEqual(pending["delegation_suggestion"]["requirements"], [1])
                    self.assertEqual(pending["delegation_suggestion"]["reason"], "outside_guide")
                    self.assertEqual(pending["external_requests"], 0)
                    done = await workflow("verify", revision=planned["revision"], result={
                        "task": 1, "outcome": "passed", "evidence": "Un producto visible tras reiniciar.",
                    })
                    self.assertEqual(done["status"], "verified")
                    guide = await session.call_tool("provider_guide", {"provider": "gemini"})
                    self.assertIn(PROVIDERS["gemini"].site, guide.content[0].text)
                    exercise = await session.call_tool("provider_guide", {"exercise": "announced"})
                    self.assertFalse(exercise.isError)
                    self.assertIn('"real_requests": 0', exercise.content[0].text)
                    oracle = await session.call_tool("consult_oracle", {"question": "Prueba"})
                    self.assertFalse(oracle.isError)
                    self.assertIn("Respuesta de prueba", oracle.content[0].text)
                    council = await session.call_tool("consult_council", {"question": "Prueba paralela"})
                    self.assertFalse(council.isError)
                    contents = json.dumps([item.text for item in council.content], ensure_ascii=False)
                    self.assertIn("Respuesta de prueba", contents)
                    self.assertIn("429", contents)
                    self.assertNotIn("example-secret", contents)
                    denied = await session.call_tool("inspect_visual", {"image_id": "missing", "question": "describe"})
                    self.assertTrue(denied.isError)
                    usage = await session.call_tool("usage_status", {})
                    self.assertFalse(usage.isError)
                    self.assertEqual(usage.structuredContent["today"][0]["failed"], 1)
                    self.assertEqual(usage.structuredContent["today"][1]["completed"], 2)

        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            for provider in ("ollama", "groq"):
                ledger.save_profile(Profile(provider, PROVIDERS[provider].model, True))
            asyncio.run(check(directory))
            checkpoint = Ledger(Path(directory)).load_checkpoint("sitio-demo")
            self.assertEqual(checkpoint["next_step"], "Probar la persistencia tras reiniciar")
            resumed = project_workflow(Ledger(Path(directory)), "inventario-local", details=True)
            self.assertEqual(resumed["status"], "verified")
            self.assertEqual(resumed["workflow"]["results"]["1"]["evidence"], "Un producto visible tras reiniciar.")


class DevelopmentTests(unittest.TestCase):
    def test_chooses_shared_data_guide_and_respects_existing_technology(self):
        goal = "Haz una web con base de datos"
        plan = plan_task(goal, audience="shared")
        self.assertEqual(plan["guide"], "web_data_shared")
        self.assertIn("Django", plan["approach"])
        self.assertTrue(any("una segunda cuenta" in test for test in plan["verify"]))
        existing = plan_task(goal, audience="shared", existing_project=True)
        self.assertIn("arquitectura y dependencias del proyecto", existing["approach"])
        self.assertNotIn("Django", existing["approach"])
        personal = plan_task(goal + " para uso personal")
        self.assertNotIn("question", personal)

    def test_diagnostic_distinguishes_repetition_from_new_evidence(self):
        first = FailedAttempt("Abrir formulario", "pantalla vacía")
        advanced = FailedAttempt("Abrir formulario", "pantalla vacía", new_evidence=True)
        changed = FailedAttempt("Guardar formulario", "pantalla vacía")
        self.assertTrue(plan_task("Formulario", attempts=[first, first])["repeated_failure"])
        self.assertFalse(plan_task("Formulario", attempts=[first, advanced])["repeated_failure"])
        self.assertFalse(plan_task("Formulario", attempts=[first, changed])["repeated_failure"])

    def test_checkpoint_rejects_a_recognized_secret_and_preserves_previous_state(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            checkpoint = Checkpoint("Completar diseño", [], ["Prueba de teclado aprobada"], "Probar en móvil")
            work_checkpoint(ledger, "diseno", checkpoint)
            credential = "nvapi-example-should-stay-out"
            with self.assertRaisesRegex(ValueError, "Quita la credencial") as error:
                work_checkpoint(ledger, "diseno", replace(checkpoint, next_step=credential))
            self.assertNotIn(credential, str(error.exception))
            with self.assertRaisesRegex(ValueError, "nombre de tarea sin credenciales") as error:
                work_checkpoint(ledger, credential, checkpoint)
            self.assertNotIn(credential, str(error.exception))
            self.assertEqual(work_checkpoint(ledger, "diseno")["checkpoint"]["next_step"], "Probar en móvil")


class WorkflowTests(unittest.TestCase):
    def test_local_delegation_suggestion_counts_distinct_failures_in_current_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))

            def work(operation="status", *, data=ledger, **arguments):
                return project_workflow(data, "sitio-local", operation, **arguments)

            spec = Specification("Construir un sitio web", [Requirement("La web carga", "Abrir la página")])
            plan = WorkPlan("Reutilizar el servidor", [WorkItem("Abrir la web de inicio", [1])])
            work("specify", specification=spec)
            revision = work("plan", revision=1, plan=plan)["revision"]
            self.assertNotIn("delegation_suggestion", work())
            for index in range(3):
                failure = Verification(1, "failed", f"Intento observado {index + 1} devuelve HTTP 502")
                revision = work("verify", revision=revision, result=failure)["revision"]
                self.assertEqual(work("verify", revision=revision, result=failure)["revision"], revision)
                resumed = work(data=Ledger(Path(directory)))
                self.assertEqual(resumed["external_requests"], 0)
                self.assertEqual(resumed["verified"], 0)
                if index < 2:
                    self.assertNotIn("delegation_suggestion", resumed)
                else:
                    self.assertEqual(resumed["delegation_suggestion"]["reason"], "repeated_failures")
            self.assertEqual(ledger.status()["today"], [])
            changed = replace(plan, approach="Usar el entorno de prueba del mismo servidor")
            revision = work("plan", revision=revision, plan=changed)["revision"]
            self.assertNotIn("delegation_suggestion", work())
            verified = work("verify", revision=revision, result=Verification(1, "passed", "La página devolvió 200"))
            self.assertEqual(verified["status"], "verified")
            self.assertNotIn("delegation_suggestion", work())

    def test_review_blocks_incomplete_plans_and_keeps_evidence_in_older_revisions(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))

            def work(operation, **arguments):
                return project_workflow(ledger, "inventario-local", operation, **arguments)

            spec = Specification("Guardar productos", [
                Requirement("Guarda", "Reinicia y abre la lista"),
                Requirement("Valida", "Envía un nombre vacío"),
            ], open_questions=["¿Es de uso personal?"])
            first = work("specify", specification=spec)
            self.assertEqual(first["status"], "clarify")
            self.assertEqual(first["questions"], ["¿Es de uso personal?"])
            partial = WorkPlan("Usar SQLite", [WorkItem("Guardar", [1])])
            with self.assertRaisesRegex(ValueError, "preguntas abiertas"):
                work("plan", revision=1, plan=partial)
            work("specify", revision=1, specification=replace(spec, open_questions=[], constraints=["Uso personal"]))
            with self.assertRaisesRegex(ValueError, "revisión"):
                work("plan", revision=1, plan=partial)
            work("plan", revision=2, plan=partial)
            self.assertEqual(work("review")["uncovered_requirements"], [2])
            with self.assertRaisesRegex(ValueError, "todos los requisitos"):
                work("verify", revision=3, result=Verification(1, "passed", "La lista abrió"))
            with self.assertRaisesRegex(ValueError, "tareas anteriores"):
                work("plan", revision=3, plan=WorkPlan("Usar SQLite", [WorkItem("Guardar", [1, 2], [2])]))

            plan = WorkPlan("Usar SQLite", [WorkItem("Guardar", [1]), WorkItem("Validar", [2], [1])])
            work("plan", revision=3, plan=plan)
            with self.assertRaisesRegex(ValueError, "depende"):
                work("verify", revision=4, result=Verification(2, "passed", "Nombre vacío rechazado"))
            with self.assertRaisesRegex(ValueError, "Quita la credencial"):
                work("verify", revision=4, result=Verification(1, "passed", "nvapi-pretend-key-is-private"))
            verified = work("verify", revision=4, result=Verification(1, "passed", "La lista abrió"))
            self.assertEqual(verified["next_task"]["id"], 2)
            done = work("verify", revision=5, result=Verification(2, "passed", "Nombre vacío rechazado"))
            self.assertEqual(done["status"], "verified")
            changed = work("verify", revision=6, result=Verification(1, "failed", "La lista dejó de abrir"))
            self.assertEqual(changed["status"], "verification_failed")
            self.assertEqual(changed["verified"], 0)
            self.assertEqual(changed["verification_changes"], {"task": 1, "change": "regression", "recheck": [2]})
            self.assertEqual(work("status", revision=6)["status"], "verified")
            self.assertEqual(work("status")["verification_changes"], changed["verification_changes"])
            fixed = work("verify", revision=7, result=Verification(1, "passed", "La lista volvió a abrir"))
            self.assertEqual(fixed["verification_changes"], {"task": 1, "change": "fixed", "recheck": []})
            self.assertEqual(fixed["next_task"]["id"], 2)

    def test_only_one_concurrent_update_can_append_a_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            with ThreadPoolExecutor(max_workers=2) as workers:
                saved = list(workers.map(lambda index: ledger.append_workflow("prueba", 0, {"run": index}), (1, 2)))
            self.assertEqual(saved.count(True), 1)
            self.assertEqual(ledger.load_workflow("prueba")[0], 1)


class LedgerTests(unittest.TestCase):
    def test_concurrent_calls_obey_the_remote_request_cap(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))

            def reserve(_):
                try:
                    return ledger.reserve("groq", remote=True)
                except ProviderError:
                    return None

            with ThreadPoolExecutor(max_workers=10) as pool:
                admitted = [attempt for attempt in pool.map(reserve, range(12)) if attempt is not None]
            self.assertEqual(len(admitted), REMOTE_RPM)
            self.assertEqual(len(set(admitted)), len(admitted))

    def test_failed_requests_consume_the_local_attempt_but_report_no_tokens(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            with patch("demiurge.router.ask", side_effect=ProviderError("Error de prueba")):
                with self.assertRaises(ProviderError):
                    request(ledger, "groq", "fake-model", PRACTICE_PROMPT, 40, "example-secret")
            row = ledger.status()["today"][0]
            self.assertEqual((row["attempts"], row["failed"], row["input_samples"]), (1, 1, 0))

    def test_amd_without_automatic_permission_remains_a_direct_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            ledger.save_profile(Profile("amd", "example-model", False))
            with self.assertRaisesRegex(ProviderError, "Activa"):
                asyncio.run(consult(ledger, "Prueba", 1))
            with patch("demiurge.router.stored_key", return_value="fixture-key"), patch(
                "demiurge.router.request", return_value=Reply("Listo", 12, 8),
            ):
                results = asyncio.run(consult(ledger, "Prueba", 1, "amd"))
                self.assertEqual(results[0]["provider"], "amd")
                self.assertTrue(results[0]["ok"])


class EvaluationTests(unittest.TestCase):
    def build_manifest(self, folder: Path) -> tuple[Path, dict]:
        for session, count in (("base", 100), ("opt", 60), ("review", 5)):
            data = {
                "type": "result", "session_id": session, "is_error": False,
                "usage": dict.fromkeys(USAGE_FIELDS, count), "total_cost_usd": count / 10_000,
                "result": "private-model-output",
            }
            (folder / f"{session}.json").write_text(json.dumps(data), encoding="utf-8")
        return folder / "manifest.json", {
            "version": 1,
            "model": "fixed-model",
            "pairs": [{
                "id": "scenario-1",
                "baseline": {"result": "base.json", "tests_passed": True, "auxiliary": []},
                "optimized": {"result": "opt.json", "tests_passed": False, "auxiliary": ["review.json"]},
            }],
        }

    def test_reports_regression_and_counts_auxiliary_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            path, manifest = self.build_manifest(Path(directory))
            path.write_text(json.dumps(manifest), encoding="utf-8")
            report = compare_manifest(path)
            self.assertIn("Tokens totales: 260", report)
            self.assertIn("Coste estimado total (USD): 0.006500", report)
            self.assertIn("Tareas con éxito solo en base: scenario-1", report)
            self.assertNotIn("private-model-output", report)

    def test_duplicate_sessions_cannot_inflate_the_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path, manifest = self.build_manifest(Path(directory))
            manifest["pairs"][0]["optimized"]["auxiliary"] = ["base.json"]
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "repite una sesión"):
                compare_manifest(path)
