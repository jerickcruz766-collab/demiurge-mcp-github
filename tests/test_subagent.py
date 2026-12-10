import asyncio
import json
import secrets
import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server
from demiurge.subagent import (
    MAX_FILE_BYTES,
    cancel,
    prepare,
    status,
    submit,
    undo,
)
from demiurge.workspace import Workspace


class SubagentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        parent = Path(self.temporary.name)
        project = parent / "demo"
        project.mkdir()
        self.workspace = Workspace.bind(project)
        self.ledger = Ledger(parent / "state")
        self.memory = self.workspace.store(self.ledger)
        self.key = secrets.token_bytes(32)

    def start(self, goal="Una landing para una panadería", task_type="web"):
        return prepare(self.memory, self.workspace, goal, task_type)

    def preview(self, run, files=None):
        return submit(self.memory, self.workspace, run["run_id"], files or run["starter_files"],
                      confirm=False, key=self.key)

    def confirm(self, run, files=None, token=None):
        files = files or run["starter_files"]
        token = token or self.preview(run, files)["confirm_token"]
        return submit(self.memory, self.workspace, run["run_id"], files,
                      confirm=True, confirm_token=token, key=self.key)

    def test_prepare_returns_plan_and_starter_files_without_writing(self):
        run = self.start()
        self.assertEqual(run["status"], "waiting_for_host")
        self.assertEqual(run["external_requests"], 0)
        self.assertEqual(set(run["starter_files"]), set(run["plan"]["artifacts"]))
        self.assertIn("subagent_submit", run["prompt"])
        self.assertFalse((self.workspace.root / "index.html").exists())
        self.assertFalse((self.workspace.root / "style.css").exists())

    def test_preview_does_not_write_and_confirmation_writes_and_receipts(self):
        run = self.start()
        preview = self.preview(run)
        self.assertEqual(preview["status"], "preview")
        self.assertTrue(preview["preview"])
        self.assertEqual(len(preview["confirm_token"]), 64)
        self.assertEqual(preview["files"]["index.html"]["action"], "create")
        self.assertFalse((self.workspace.root / "index.html").exists())

        result = self.confirm(run, token=preview["confirm_token"])
        self.assertEqual(result["status"], "completed")
        self.assertTrue((self.workspace.root / "index.html").is_file())
        self.assertTrue((self.workspace.root / "style.css").is_file())
        self.assertTrue((self.workspace.root / "app.js").is_file())
        self.assertEqual(result["receipt"]["predicate"]["result"]["outcome"], "passed")
        self.assertFalse(result["receipt"]["predicate"]["result"]["self_evaluated"])
        self.assertEqual(status(self.memory, self.workspace, run["run_id"])["status"], "completed")
        self.assertEqual(result["checks"][-1]["outcome"], "passed")

    def test_repeated_submit_is_idempotent(self):
        run = self.start()
        first = self.confirm(run)
        second = submit(self.memory, self.workspace, run["run_id"], run["starter_files"],
                        confirm=True, confirm_token="no-importa", key=self.key)
        self.assertEqual(second["receipt"]["id"], first["receipt"]["id"])
        self.assertEqual(second["files"], first["files"])

    def test_undo_restores_previous_file_and_deletes_created_files(self):
        run = self.start()
        index = self.workspace.root / "index.html"
        index.write_text("CONTENIDO ANTERIOR", encoding="utf-8")
        preview = self.preview(run)
        self.assertEqual(preview["files"]["index.html"]["action"], "overwrite")
        self.confirm(run, token=preview["confirm_token"])
        self.assertNotEqual(index.read_text(encoding="utf-8"), "CONTENIDO ANTERIOR")
        result = undo(self.memory, self.workspace, run["run_id"])
        self.assertEqual(result["status"], "undone")
        self.assertEqual(index.read_text(encoding="utf-8"), "CONTENIDO ANTERIOR")
        self.assertFalse((self.workspace.root / "style.css").exists())
        self.assertFalse((self.workspace.root / "app.js").exists())

    def test_failed_checks_keep_a_failed_receipt_and_can_be_undone(self):
        run = self.start()
        files = dict(run["starter_files"])
        files["index.html"] = "<html lang='es'><body><h1>Hola</h1></body></html>"
        result = self.confirm(run, files=files)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["receipt"]["predicate"]["result"]["outcome"], "failed")
        self.assertTrue((self.workspace.root / "index.html").exists())
        undo(self.memory, self.workspace, run["run_id"])
        self.assertFalse((self.workspace.root / "index.html").exists())

    def test_rejects_paths_outside_the_project(self):
        run = self.start()
        files = dict(run["starter_files"])
        files["../evil.txt"] = "x"
        with self.assertRaisesRegex(ValueError, "ruta|archivo"):
            self.preview(run, files)
        files = dict(run["starter_files"])
        files["C:\\evil.txt"] = "x"
        with self.assertRaisesRegex(ValueError, "ruta|archivo"):
            self.preview(run, files)

    def test_rejects_missing_extra_large_and_secret_files(self):
        run = self.start()
        missing = dict(run["starter_files"])
        missing.pop("style.css")
        with self.assertRaisesRegex(ValueError, "Faltan"):
            self.preview(run, missing)

        extra = dict(run["starter_files"])
        extra["extra.txt"] = "x"
        with self.assertRaisesRegex(ValueError, "no declarados"):
            self.preview(run, extra)

        large = dict(run["starter_files"])
        large["index.html"] = "a" * (MAX_FILE_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "supera"):
            self.preview(run, large)

        secret = dict(run["starter_files"])
        secret["index.html"] = "sk-" + "A" * 24
        with self.assertRaisesRegex(ValueError, "credencial"):
            self.preview(run, secret)

    def test_cancel_blocks_submit_and_unknown_run_is_rejected(self):
        run = self.start()
        self.assertEqual(cancel(self.memory, self.workspace, run["run_id"])["status"], "cancelled")
        with self.assertRaisesRegex(ValueError, "cancelada"):
            self.preview(run)
        with self.assertRaisesRegex(ValueError, "No encuentro"):
            status(self.memory, self.workspace, "sub-0000000000000000")

    def test_repeated_failed_content_is_rejected(self):
        run = self.start()
        files = dict(run["starter_files"])
        files["index.html"] = "<html lang='es'><body><h1>Hola</h1></body></html>"
        self.confirm(run, files=files)
        with self.assertRaisesRegex(ValueError, "ya falló"):
            self.preview(run, files)

    def test_data_task_checks_python_syntax_and_readme(self):
        run = self.start("Resume un CSV de ventas", "data")
        self.assertEqual(set(run["starter_files"]), {"analysis.py", "README.md"})
        result = self.confirm(run)
        self.assertEqual(result["status"], "completed")
        self.assertTrue((self.workspace.root / "analysis.py").is_file())
        self.assertTrue((self.workspace.root / "README.md").is_file())
        self.assertTrue(any(check["kind"] == "python_syntax" and check["outcome"] == "passed"
                            for check in result["checks"]))

    def test_large_existing_file_is_not_overwritten_without_snapshot(self):
        run = self.start()
        (self.workspace.root / "index.html").write_bytes(b"x" * (1024 * 1024 + 1))
        preview = self.preview(run)
        self.assertEqual(preview["files"]["index.html"]["action"], "blocked")
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            self.confirm(run, token=preview["confirm_token"])

    def test_existing_project_uses_target_files_and_profile(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "tests").mkdir()
        (self.workspace.root / "pyproject.toml").write_text(
            '[project]\nname="demo"\ndependencies=["pytest"]\n', encoding="utf-8")
        (self.workspace.root / "src" / "app.py").write_text("def old():\n    return 1\n", encoding="utf-8")
        (self.workspace.root / "tests" / "test_app.py").write_text("def test_old():\n    assert True\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Añade una función", mode="existing",
                      target_files=["src/app.py", "tests/test_app.py"])
        self.assertEqual(run["status"], "waiting_for_host")
        self.assertEqual(run["task_type"], "project")
        self.assertEqual(run["starter_files"], {})
        self.assertEqual({target["action"] for target in run["targets"]}, {"modify"})
        self.assertTrue(all(target["base_sha256"] for target in run["targets"]))
        self.assertIn("pytest", run["profile"]["frameworks"])
        preview = self.preview(run, {
            "src/app.py": "def new():\n    return 2\n",
            "tests/test_app.py": "def test_new():\n    assert True\n",
        })
        self.assertEqual(preview["files"]["src/app.py"]["action"], "overwrite")
        self.assertIn("diff", preview["files"]["src/app.py"])
        result = self.confirm(run, {
            "src/app.py": "def new():\n    return 2\n",
            "tests/test_app.py": "def test_new():\n    assert True\n",
        }, token=preview["confirm_token"])
        self.assertEqual(result["status"], "completed")
        self.assertIn("def new", (self.workspace.root / "src" / "app.py").read_text(encoding="utf-8"))
        self.assertEqual(result["receipt"]["predicate"]["evidence"]["brain"], "host")

    def test_existing_project_without_targets_returns_needs_targets(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "pyproject.toml").write_text(
            '[project]\nname="demo"\ndependencies=["pytest"]\n', encoding="utf-8")
        (self.workspace.root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Añade algo", task_type="auto")
        self.assertEqual(run["status"], "needs_targets")
        self.assertEqual(run["starter_files"], {})
        self.assertEqual(run["plan"]["artifacts"], [])
        with self.assertRaisesRegex(ValueError, "target_files"):
            self.preview(run, {})

    def test_auto_keeps_scaffold_for_a_bare_manifest(self):
        (self.workspace.root / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Una landing", task_type="web")
        self.assertEqual(run["status"], "waiting_for_host")
        self.assertTrue(run["starter_files"])
        self.assertIn("index.html", run["starter_files"])

    def test_python_manifest_without_source_avoids_generic_web_scaffold(self):
        (self.workspace.root / "pyproject.toml").write_text(
            '[project]\nname="demo"\ndependencies=["pytest"]\n', encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Empieza el proyecto", task_type="auto")
        self.assertEqual(run["mode_resolved"], "scaffold_guided")
        self.assertEqual(set(run["starter_files"]), {"README.md"})
        self.assertNotIn("index.html", run["starter_files"])
        self.assertIn("Manifiesto", run["mode_reason"])

    def test_source_without_manifest_uses_existing_mode(self):
        (self.workspace.root / "app.py").write_text("print('ok')\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Añade algo", task_type="auto")
        self.assertEqual(run["mode_resolved"], "existing")
        self.assertEqual(run["status"], "needs_targets")
        self.assertEqual(run["starter_files"], {})

    def test_auto_uses_targets_for_a_real_react_project(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "package.json").write_text(json.dumps({
            "name": "demo", "dependencies": {"react": "19"},
        }), encoding="utf-8")
        (self.workspace.root / "src" / "App.tsx").write_text("export function App() { return null }\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Añade un componente", task_type="web")
        self.assertEqual(run["status"], "needs_targets")
        self.assertEqual(run["starter_files"], {})

    def test_target_files_reject_blocked_paths(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
        (self.workspace.root / "src" / "app.ts").write_text("export const app = 1;\n", encoding="utf-8")
        for target in ("node_modules/x.js", ".env", "package.json", "../x.py", "src/app.exe", "src/APP.ts"):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    prepare(self.memory, self.workspace, "Cambia algo", mode="existing", target_files=[target])

    def test_profile_change_between_prepare_and_confirm_is_rejected(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "pyproject.toml").write_text(
            '[project]\nname="demo"\ndependencies=["pytest"]\n', encoding="utf-8")
        (self.workspace.root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Cambia app", mode="existing", target_files=["src/app.py"])
        preview = self.preview(run, {"src/app.py": "print('nuevo')\n"})
        (self.workspace.root / "pyproject.toml").write_text(
            '[project]\nname="demo"\ndependencies=["pytest", "fastapi"]\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "proyecto cambió"):
            self.confirm(run, {"src/app.py": "print('nuevo')\n"}, token=preview["confirm_token"])

    def test_base_change_between_preview_and_confirm_is_rejected(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "pyproject.toml").write_text('[project]\nname="demo"\n', encoding="utf-8")
        (self.workspace.root / "src" / "app.py").write_text("print('viejo')\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Cambia app", mode="existing", target_files=["src/app.py"])
        preview = self.preview(run, {"src/app.py": "print('nuevo')\n"})
        (self.workspace.root / "src" / "app.py").write_text("print('otro')\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "cambió desde el preview"):
            self.confirm(run, {"src/app.py": "print('nuevo')\n"}, token=preview["confirm_token"])

    def test_undo_refuses_to_overwrite_a_manual_edit(self):
        (self.workspace.root / "src").mkdir()
        (self.workspace.root / "pyproject.toml").write_text('[project]\nname="demo"\n', encoding="utf-8")
        (self.workspace.root / "src" / "app.py").write_text("print('viejo')\n", encoding="utf-8")
        run = prepare(self.memory, self.workspace, "Cambia app", mode="existing", target_files=["src/app.py"])
        result = self.confirm(run, {"src/app.py": "print('nuevo')\n"})
        self.assertEqual(result["status"], "completed")
        (self.workspace.root / "src" / "app.py").write_text("print('manual')\n", encoding="utf-8")
        undone = undo(self.memory, self.workspace, run["run_id"])
        self.assertIn("src/app.py", undone["conflicts"])
        self.assertIn("manual", (self.workspace.root / "src" / "app.py").read_text(encoding="utf-8"))

    def test_tools_are_registered(self):
        server = create_server(self.ledger, workspace=self.workspace)
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        self.assertTrue({"subagent_prepare", "subagent_submit", "subagent_status",
                         "subagent_cancel", "subagent_undo", "project_profile"} <= names)
        prompts = {prompt.name for prompt in asyncio.run(server.list_prompts())}
        self.assertIn("subagent_playbook", prompts)
