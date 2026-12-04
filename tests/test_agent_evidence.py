import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demiurge.agent import watch_project_checks
from demiurge.continuation import continue_capsule
from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server
from demiurge.workspace import Workspace


PAGE = """<!doctype html><html lang="es"><head><title>Faro de Papel</title></head>
<body><h1>Faro de <em>Papel</em></h1><nav><a href="#horarios">Horarios</a>
<a href="#contacto">Contacto</a></nav><section id="horarios">10 a 18</section>
<section id="visita">Información para visitar</section></body></html>"""


class AgentEvidenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        folder = Path(sandbox.name)
        project = folder / "faro"
        project.mkdir()
        self.workspace = Workspace.bind(project)
        self.ledger = Ledger(folder / "memory")
        self.file = project / "index.html"
        self.file.write_text(PAGE, encoding="utf-8")

    async def tool(self, tool, **payload):
        server = create_server(self.ledger, workspace=self.workspace)
        _, data = await server.call_tool(tool, payload)
        return data

    async def plan(self, goal="Preparar Faro de Papel para revisión", decision=True, revision=None):
        spec = await self.tool("development_workflow", name="faro", operation="specify", revision=revision,
                               specification={"goal": goal, "requirements": [{"behavior": "Navegación y título correctos",
                                                                                 "check": "Enlaces y editoriales estáticos"}]})
        tasks = [{"title": name, "requirements": [1], "local_check": {"kind": kind, "path": "index.html"}}
                 for name, kind in (("Navegación", "html_links"), ("Edición", "html_editorial"))]
        if decision:
            tasks.append({"title": "Autorizar esta versión para revisión humana", "requirements": [1], "after": [1, 2]})
        return await self.tool("development_workflow", name="faro", operation="plan", revision=spec["revision"],
                               plan={"approach": "Comprobar los archivos autorizados", "tasks": tasks})

    async def test_faro_checks_reuse_the_same_bytes_and_bind_human_decisions(self):
        saved = await self.plan()
        observed = await self.tool("agent_check", name="faro", revision=saved["revision"])
        links, editorial = observed["local_checks"]
        self.assertEqual((links["outcome"], editorial["outcome"]), ("failed", "passed"))
        self.assertIn("1/2", links["evidence"])
        self.assertIn("4/4", editorial["evidence"])
        self.assertEqual(links["artifact_sha256"], editorial["artifact_sha256"])
        self.assertEqual(observed["external_requests"], 0)
        repeat = await self.tool("agent_check", name="faro", revision=observed["revision"])
        self.assertTrue(all(row["reused"] for row in repeat["local_checks"]))
        self.assertEqual(repeat["revision"], observed["revision"])

        fixed_html = PAGE.replace("#contacto", "#visita")
        self.file.write_text(fixed_html, encoding="utf-8")
        fixed = await self.tool("agent_check", name="faro", revision=repeat["revision"])
        self.assertTrue(all(row["outcome"] == "passed" and not row["reused"] for row in fixed["local_checks"]))
        self.assertIn("2/2", fixed["local_checks"][0]["evidence"])
        self.assertEqual(fixed["next_task"]["id"], 3)
        capsule = await self.tool("agent_export", name="faro")
        self.assertEqual({entry["artifact_sha256"] for entry in capsule["observations"]},
                         {fixed["local_checks"][0]["artifact_sha256"]})
        self.assertNotIn("Información para visitar", json.dumps(capsule, ensure_ascii=False))
        self.assertEqual(continue_capsule(None, json.dumps(capsule))["checkpoint"]["verified"], [])
        result = {"task": 3, "outcome": "passed", "evidence": "La persona revisó la versión indicada."}
        approved = await self.tool("development_workflow", name="faro", operation="verify", revision=fixed["revision"], result=result)
        self.assertEqual(approved["status"], "verified")

        self.file.write_text(fixed_html + "\n<!-- versión nueva -->", encoding="utf-8")
        with self.assertRaisesRegex(Exception, "versión del archivo"):
            await self.tool("development_workflow", name="faro", operation="verify", revision=approved["revision"], result=result)
        renewed = await self.tool("agent_check", name="faro", revision=approved["revision"])
        self.assertEqual(renewed["next_task"]["id"], 3)
        self.assertEqual(renewed["local_checks"][0]["verification_changes"]["recheck"], [3])
        draft = await self.plan("Mantener un borrador privado", decision=False, revision=renewed["revision"])
        reused = await self.tool("agent_check", name="faro", revision=draft["revision"])
        self.assertEqual(reused["total_tasks"], 2)
        self.assertTrue(all(row["reused"] for row in reused["local_checks"]))

    async def test_watch_checkpoints_progress_and_deduplicates_equal_content(self):
        planned = await self.plan(decision=False)
        store = self.workspace.store(self.ledger)
        with patch("demiurge.agent.sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            watch_project_checks(store, self.workspace, "faro", planned["revision"], seconds=30, interval=1)
        first = store.read_wait("faro")
        self.assertEqual((first["watch"], first["runs"]), ("waiting", 1))
        for _ in range(3):
            self.file.write_text(PAGE, encoding="utf-8")
        with patch("demiurge.agent.sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            watch_project_checks(self.workspace.store(self.ledger), self.workspace, "faro", None, seconds=None)
        self.assertEqual(store.read_wait("faro")["runs"], 1)
        for _ in range(3):
            self.file.write_text(PAGE.replace("#contacto", "#visita"), encoding="utf-8")
        continued = watch_project_checks(self.workspace.store(self.ledger), self.workspace, "faro", None, seconds=None)
        self.assertEqual((continued["watch"], continued["runs"], continued["verified"]), ("finished", 2, 2))
        self.assertEqual(store.read_wait("faro")["deadline"], first["deadline"])
