import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from demiurge.ledger import Ledger
from demiurge.local_checks import inspect_file, relative_check_path
from demiurge.mcp_server import create_chatgpt_preview, create_server
from demiurge.workspace import Workspace


class LocalAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        parent = Path(directory.name)
        project = parent / "demo"
        project.mkdir()
        self.workspace = Workspace.bind(project)
        self.store = Ledger(parent / "state")
        (project / "README.md").write_text("Bienvenida al proyecto\nMARCA PRIVADA", encoding="utf-8")
        (project / "package.json").write_text('{"name":"demo"}', encoding="utf-8")

    async def tool(self, tool, **arguments):
        server = create_server(self.store, workspace=self.workspace)
        _, result = await server.call_tool(tool, arguments)
        return result

    async def plan(self):
        spec = await self.tool("development_workflow", name="publicar", operation="specify", specification={
            "goal": "Preparar publicación", "requirements": [{"behavior": "Comprobar archivos", "check": "Archivos listos"}],
        })
        return await self.tool("development_workflow", name="publicar", operation="plan", revision=spec["revision"], plan={
            "approach": "Comprobar solo los archivos indicados",
            "tasks": [
                {"title": "Comprobar la guía", "requirements": [1], "learning_context": "documentacion",
                 "local_check": {"kind": "contains_text", "path": "README.md", "text": "Bienvenida"}},
                {"title": "Validar el manifiesto", "requirements": [1],
                 "local_check": {"kind": "json_object", "path": "package.json"}},
                {"title": "Revisar en el navegador", "requirements": [1], "after": [1, 2]},
                {"title": "Comprobar la página", "requirements": [1], "after": [3],
                 "local_check": {"kind": "file_exists", "path": "index.html"}},
            ],
        })

    async def test_parallel_checks_resume_from_cli_and_detect_regression(self):
        initial = await self.plan()
        barrier = Barrier(2, timeout=5)

        def parallel(check, artifact, ledger):
            barrier.wait()
            return inspect_file(check, artifact, ledger)

        with patch("demiurge.agent.inspect_file", side_effect=parallel):
            reviewed = await self.tool("agent_check", name="publicar", revision=initial["revision"])
        self.assertEqual([item["outcome"] for item in reviewed["local_checks"]], ["passed", "passed"])
        self.assertEqual(reviewed["waiting_checks"], [4])
        self.assertEqual(reviewed["next_task"]["id"], 3)
        self.assertEqual(reviewed["external_requests"], 0)
        self.assertNotIn("MARCA PRIVADA", json.dumps(reviewed))
        memory = await self.tool("brain_memory", context="documentacion")
        self.assertEqual(memory["episodes"], 1)

        with self.assertRaisesRegex(Exception, "revisión"):
            await self.tool("agent_check", name="publicar", revision=initial["revision"])
        await self.tool("development_workflow", name="publicar", operation="verify", revision=reviewed["revision"],
                        result={"task": 3, "outcome": "passed", "evidence": "Vista revisada correctamente."})
        (self.workspace.root / "index.html").touch()
        args = [sys.executable, "-X", "utf8", "-m", "demiurge", "agent-check", "publicar",
                "--project-root", str(self.workspace.root)]
        env = {**os.environ, "DEMIURGE_HOME": str(self.store.path.parent)}
        finished = json.loads(subprocess.check_output(args, encoding="utf-8", env=env))
        self.assertEqual(finished["status"], "verified")
        self.assertEqual(finished["verified"], 4)
        self.assertEqual(json.loads(subprocess.check_output(args, encoding="utf-8", env=env))["revision"], finished["revision"])

        (self.workspace.root / "README.md").write_text("Contenido actualizado", encoding="utf-8")
        regressed = await self.tool("agent_check", name="publicar", revision=finished["revision"])
        self.assertEqual(regressed["local_checks"][0]["verification_changes"]["recheck"], [3, 4])
        self.assertEqual(regressed["waiting_checks"], [4])

    async def test_large_input_leaves_a_blocker_and_preview_has_no_file_tool(self):
        plan = await self.plan()
        (self.workspace.root / "README.md").write_bytes(b"x" * (1024 * 1024 + 1))
        blocked = await self.tool("agent_check", name="publicar", revision=plan["revision"])
        self.assertEqual(blocked["status"], "local_check_blocked")
        self.assertEqual(blocked["local_checks"][0]["outcome"], "blocked")
        self.assertEqual(blocked["waiting_checks"], [4])
        names = {tool.name for tool in await create_chatgpt_preview().list_tools()}
        self.assertNotIn("agent_check", names)

    def test_paths_cannot_escape_the_project_or_name_special_files(self):
        for path in ("../fuera.txt", "..\\fuera.txt", "D:relativo", "C:/fuera.txt", "//equipo/recurso",
                     "package.json:stream", "./.env", "datos/NUL.txt", "datos.txt."):
            with self.subTest(path=path), self.assertRaises(ValueError):
                relative_check_path(path)

    def test_codex_profiles_are_opt_in_idempotent_and_preserve_existing_profiles(self):
        install = [sys.executable, "-X", "utf8", "-m", "demiurge", "install-project",
                   "--project-root", str(self.workspace.root)]
        folder = self.workspace.root / ".codex" / "agents"
        subprocess.run(install, capture_output=True, check=True)
        self.assertFalse(folder.exists())
        subprocess.run([*install, "--subagents"], capture_output=True, check=True)
        names = {path.stem for path in folder.glob("*.toml")}
        self.assertEqual(names, {"demiurge_plan_review", "demiurge_evidence_review"})
        first = {path: path.read_bytes() for path in folder.glob("*.toml")}
        subprocess.run([*install, "--subagents"], capture_output=True, check=True)
        self.assertEqual(first, {path: path.read_bytes() for path in first})
        custom = folder / "demiurge_plan_review.toml"
        custom.write_text('name = "demiurge_plan_review"\n', encoding="utf-8")
        rejected = subprocess.run([*install, "--subagents"], capture_output=True, encoding="utf-8")
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("perfil distinto", rejected.stderr)
        self.assertEqual(custom.read_text(encoding="utf-8"), 'name = "demiurge_plan_review"\n')
