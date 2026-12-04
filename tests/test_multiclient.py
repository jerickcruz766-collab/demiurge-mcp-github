import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demiurge.agent import watch_project_checks
from demiurge.continuation import continue_capsule, portable_page
from demiurge.ledger import Ledger
from demiurge.local_checks import LocalCheck
from demiurge.mcp_server import create_chatgpt_preview, create_server
from demiurge.project_setup import install_client_project, install_project_skills
from demiurge.workflow import Requirement, Specification, WorkItem, WorkPlan, project_workflow
from demiurge.workspace import Workspace


class MultiClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ledger = Ledger(self.root / "store")

    def workspace(self, name):
        project = self.root / name
        project.mkdir()
        return Workspace.bind(project)

    def test_installers_bind_projects_and_preserve_other_configuration(self):
        cases = (
            ("opencode", "opencode.json", {"mcp": {"other": {"type": "remote"}}}, ("mcp",)),
            ("opencode-v2", "opencode.json", {"mcp": {"servers": {"other": {"type": "remote"}}}}, ("mcp", "servers")),
            ("claude-code", ".mcp.json", {"mcpServers": {"other": {"command": "example"}}}, ("mcpServers",)),
        )
        for client, filename, config, keys in cases:
            with self.subTest(client=client):
                workspace = self.workspace(client)
                path = workspace.root / filename
                path.write_text(json.dumps({"example-setting": "preserve", **config}), encoding="utf-8")
                install_client_project(workspace, client)
                first = path.read_bytes()
                install_client_project(workspace, client)
                self.assertEqual(path.read_bytes(), first)
                parsed = json.loads(first)
                self.assertEqual(parsed["example-setting"], "preserve")
                base = parsed
                previous = config
                for key in keys:
                    base, previous = base[key], previous[key]
                self.assertEqual(base["other"], previous["other"])
                command = base["demiurge"]["command"] if client.startswith("opencode") else base["demiurge"]["args"]
                self.assertIn(str(workspace.root), command)
                self.assertEqual(len(install_project_skills(workspace, client)), 3)
                if client == "opencode-v2":
                    self.assertFalse(base["demiurge"]["codemode"])
                    self.assertNotIn("enabled", base["demiurge"])

    def test_installers_keep_jsonc_and_custom_skill(self):
        workspace = self.workspace("comments")
        path = workspace.root / "opencode.jsonc"
        source = '// comentario\n{"example":true}\n'
        path.write_text(source, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "opencode.jsonc"):
            install_client_project(workspace, "opencode")
        self.assertFalse((workspace.root / "opencode.json").exists())
        self.assertEqual(path.read_text(encoding="utf-8"), source)
        files = install_project_skills(workspace, "codex")
        files[-1].write_text("Mi skill personalizada", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            install_project_skills(workspace, "codex")
        self.assertEqual(files[-1].read_text(encoding="utf-8"), "Mi skill personalizada")

    async def test_imports_pilot_and_portable_as_drafts_in_the_active_project(self):
        workspace = self.workspace("continue")
        server = create_server(self.ledger, workspace=workspace)
        pilot = json.dumps({"schema_version": 1, "recipe_version": 1, "locale": "es",
                            "task": {"goal": "Panadería", "criterion": "Abrir el menú",
                                     "candidate": [{"name": "index.html", "text": "CONTENIDO_PRIVADO"}]},
                            "evidence": [{"status": "pass", "observed": "Afirmación externa"}]})
        _, preview = await server.call_tool("continue_from_capsule", {"body": pilot})
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["checkpoint"]["verified"], [])
        self.assertNotIn("CONTENIDO_PRIVADO", json.dumps(preview))
        self.assertNotIn("Afirmación externa", json.dumps(preview, ensure_ascii=False))
        body = json.dumps({"schema": "demiurge-continuation/1", "goal": "Panadería", "criterion": "Abrir menú",
                           "proposals": ["Colocar un enlace al menú"], "next_step": "Revisar el enlace"}, ensure_ascii=False)
        _, saved = await server.call_tool("continue_from_capsule", {"body": body, "name": "panaderia"})
        _, retrieved = await server.call_tool("task_checkpoint", {"name": "panaderia"})
        self.assertEqual(saved["checkpoint"], retrieved["checkpoint"])
        self.assertEqual(saved["external_requests"], 0)
        with self.assertRaisesRegex(Exception, "otro nombre"):
            await server.call_tool("continue_from_capsule", {"body": pilot, "name": "panaderia"})
        self.assertEqual((await server.call_tool("task_checkpoint", {"name": "panaderia"}))[1], retrieved)
        with self.assertRaisesRegex(ValueError, "credencial"):
            continue_capsule(None, body.replace("Panadería", "sk-example000000000000000000000000000000"))
        self.assertNotIn("continue_from_capsule", {tool.name for tool in await create_chatgpt_preview().list_tools()})

    def test_watch_retries_only_after_a_selected_file_changes(self):
        workspace = self.workspace("watch")
        store = workspace.store(self.ledger)
        first = project_workflow(store, "publicar", operation="specify", specification=Specification(
            "Preparar la entrega", [Requirement("Entregar la página", "Existe index.html")],
        ))
        planned = project_workflow(store, "publicar", operation="plan", revision=first["revision"], plan=WorkPlan(
            "Verificar el archivo elegido", [WorkItem("Confirmar la página", [1], local_check=LocalCheck("file_exists", "index.html"))],
        ))
        pauses = []

        def change_after_second_pause(_interval):
            pauses.append(True)
            if len(pauses) == 2:
                (workspace.root / "index.html").touch()

        with patch("demiurge.agent.sleep", side_effect=change_after_second_pause):
            result = watch_project_checks(store, workspace, "publicar", planned["revision"], seconds=5, interval=1)
        self.assertEqual((result["watch"], result["runs"], len(pauses)), ("finished", 2, 2))
        self.assertEqual(result["verified"], 1)

    def test_portable_page_has_no_network_dependency(self):
        html = portable_page()
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("<!-- portable-", html)
        self.assertNotIn('src="', html)
        self.assertIn('/portable.js', portable_page(standalone=False))
