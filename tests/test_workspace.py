import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server
from demiurge.project_setup import install_codex_project
from demiurge.workspace import TEST_CONTEXT, Workspace, track_event


def event(root, call="first", response=None, command="python -m unittest discover -s tests -v"):
    return {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(root), "session_id": "session",
            "tool_use_id": call, "tool_input": {"command": command}, "tool_response": response}


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.home = root / "memory"
        for folder in (root / "Left", root / "Right"):
            (folder / "same-name").mkdir(parents=True)
        self.left = Workspace.bind(root / "Left" / "same-name")
        self.right = Workspace.bind(root / "Right" / "same-name")
        self.global_store = Ledger(self.home)

    async def tool(self, workspace, tool_name, **arguments):
        server = create_server(self.global_store, workspace=workspace)
        _, payload = await server.call_tool(tool_name, arguments)
        return payload

    async def test_workflow_binds_automatically_and_same_names_are_isolated(self):
        self.assertNotEqual(self.left.identity, self.right.identity)
        spec = await self.tool(self.left, "development_workflow", name="misma-tarea", operation="specify", specification={
            "goal": "Comprobar guardado", "requirements": [{"behavior": "Guardar", "check": "Retomar el dato guardado"}],
        })
        plan = await self.tool(self.left, "development_workflow", name="misma-tarea", operation="plan",
                               revision=spec["revision"], plan={"approach": "Medir", "tasks": [{
                                   "title": "Guardar", "requirements": [1], "learning_context": "datos", "memory_cues": ["recarga"],
                               }]})
        await self.tool(self.left, "development_workflow", name="misma-tarea", operation="verify", revision=plan["revision"],
                        result={"task": 1, "outcome": "passed", "evidence": "El dato guardado siguió disponible."})
        self.assertEqual((await self.tool(self.right, "development_workflow", name="misma-tarea"))["status"], "missing")
        # A repeated display name or a project argument copied from another chat cannot redirect storage.
        learned = await self.tool(self.left, "brain_memory", context="datos", cues=["recarga"])
        self.assertEqual(learned["project"], self.left.identity)
        self.assertEqual(learned["episodes"], 1)
        isolated = await self.tool(self.right, "brain_memory", project=self.left.identity, context="datos", cues=["recarga"])
        self.assertEqual(isolated["project"], self.right.identity)
        self.assertEqual(isolated["episodes"], 0)
        guide = await self.tool(self.left, "development_guide", goal="Crea una página web con base de datos", audience="local")
        self.assertIn("Flask", guide["approach"])
        self.assertEqual((await self.tool(None, "workspace_context"))["status"], "unbound")

    async def test_test_events_are_deduplicated_and_do_not_read_project_files(self):
        store = self.left.store(self.global_store)
        payload = event(self.left.root, response={"exit_code": 0, "output": "PRIVATE-DO-NOT-SAVE"})
        with patch.object(Path, "read_text", side_effect=AssertionError("se abrió un archivo del proyecto")), patch.object(
            Path, "iterdir", side_effect=AssertionError("se enumeró una carpeta"),
        ):
            self.assertTrue(track_event(self.left, payload, store))
            self.assertFalse(track_event(self.left, payload, store))
            self.assertFalse(track_event(self.right, payload, self.right.store(self.global_store)))
            self.assertFalse(track_event(self.left, event(self.left.root, "unknown", "arbitrary output"), store))
            self.assertFalse(track_event(self.left, event(self.left.root, "pending", {"exit_code": 0, "session_id": 12}), store))
            self.assertFalse(track_event(self.left, event(self.left.root, "compound", {"exit_code": 0}, "pytest; other"), store))
            self.assertFalse(track_event(self.left, event(self.left.root, "outside", {"exit_code": 0}, "pytest ../other"), store))
            self.assertFalse(track_event(self.left, {**payload, "tool_use_id": "remote", "tool_target_is_remote": True}, store))
        footer = "...\n----------------------------------------------------------------------\nRan 2 tests in 0.040s\n\nFAILED (failures=1)\n"
        self.assertTrue(track_event(self.left, event(self.left.root, "failure", footer), store))
        summary = await self.tool(self.left, "workspace_context")
        self.assertEqual(summary["test_episodes"], 2)
        self.assertEqual([item["evidence"] for item in summary["recent_test_history"]], ["runner-report", "exit-status"])
        self.assertNotIn("PRIVATE-DO-NOT-SAVE", json.dumps(summary))
        memory = await self.tool(self.left, "brain_memory", context=TEST_CONTEXT, cues=["runner-unittest"])
        self.assertEqual(memory["episodes"], 2)
        self.assertNotIn("PRIVATE-DO-NOT-SAVE", json.dumps(memory))
        await self.tool(self.left, "learning_memory", operation="pause")
        self.assertFalse(track_event(self.left, event(self.left.root, "paused", {"exit_code": 0}), store))

    def test_install_preserves_existing_settings_and_event_command_works(self):
        config_dir = self.left.root / ".codex"
        config_dir.mkdir()
        config = config_dir / "config.toml"
        config.write_text('model = "example"\n\n[mcp_servers.other]\ncommand = "other"\n', encoding="utf-8")
        hooks = config_dir / "hooks.json"
        custom = {"matcher": "startup", "hooks": [{"type": "command", "command": "local-original"}]}
        hooks.write_text(json.dumps({"hooks": {"SessionStart": [custom]}}), encoding="utf-8")
        paths = install_codex_project(self.left)
        original = [path.read_bytes() for path in paths]
        install_codex_project(self.left)
        self.assertEqual([path.read_bytes() for path in paths], original)
        installed = json.loads(hooks.read_text(encoding="utf-8"))
        self.assertEqual(installed["hooks"]["SessionStart"][0], custom)
        self.assertIn("[mcp_servers.other]", config.read_text(encoding="utf-8"))
        self.assertIn("--project-root", config.read_text(encoding="utf-8"))

        args = [sys.executable, "-m", "demiurge", "project-event", "--project-root", str(self.left.root)]
        env = {**os.environ, "DEMIURGE_HOME": str(self.home)}
        first = {"hook_event_name": "SessionStart", "cwd": str(self.left.root), "source": "startup"}
        run_event = lambda payload: subprocess.run(args, input=json.dumps(payload), env=env, text=True, capture_output=True, check=True)
        self.assertEqual(run_event(first).stdout, "")
        self.assertFalse(self.left.memory_directory(self.global_store).exists())
        self.assertEqual(run_event(event(self.left.root, response={"exit_code": 0})).stdout, "")
        hint = json.loads(run_event(first).stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("historial de pruebas de la carpeta activa (1)", hint)
        self.assertNotIn(str(self.left.root), hint)
