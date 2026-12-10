import json
import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger
from demiurge.project_profile import ensure, fingerprint, scan_project, summary
from demiurge.workspace import Workspace


class ProjectProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name)
        self.project = self.parent / "demo"
        self.project.mkdir()
        self.workspace = Workspace.bind(self.project)
        self.ledger = Ledger(self.parent / "state")

    def write(self, relative, content):
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_empty_workspace_has_no_manifest_or_source(self):
        profile = scan_project(self.workspace)
        self.assertFalse(profile["has_source"])
        self.assertEqual(profile["source_files"], 0)
        self.assertEqual(profile["languages"], [])
        self.assertEqual(profile["manifests"], [])
        self.assertTrue(any("manifiesto" in warning for warning in profile["warnings"]))
        self.assertEqual(len(profile["fingerprint"]), 64)

    def test_python_project_detects_pytest_fastapi_and_structure(self):
        self.write("pyproject.toml", """
[project]
name = "demo"
dependencies = ["fastapi>=0.1", "pytest>=8"]
""")
        self.write("src/demo/main.py", "def app():\n    return 1\n")
        self.write("tests/test_app.py", "def test_app():\n    assert True\n")
        self.write("README.md", "# Demo\n\nUn proyecto de prueba.\n")
        profile = scan_project(self.workspace)
        self.assertTrue(profile["has_source"])
        self.assertEqual(profile["source_files"], 2)
        self.assertIn("Python", [item["name"] for item in profile["languages"]])
        self.assertIn("FastAPI", profile["frameworks"])
        self.assertIn("pytest", profile["frameworks"])
        self.assertEqual(profile["structure"]["source_dirs"], ["src"])
        self.assertEqual(profile["structure"]["test_dirs"], ["tests"])
        self.assertEqual(profile["conventions"]["test_framework"], "pytest")
        self.assertEqual(profile["name"], "demo")

    def test_react_project_detects_typescript_and_vitest(self):
        self.write("package.json", json.dumps({
            "name": "web-demo",
            "scripts": {"test": "vitest", "build": "vite build"},
            "dependencies": {"react": "^19.0.0"},
            "devDependencies": {"typescript": "^5.7.0", "vite": "^6.0.0", "vitest": "^2.0.0"},
        }))
        self.write("src/App.tsx", "export function App() { return <main />; }\n")
        self.write("tsconfig.json", '{"compilerOptions": {"strict": true}}')
        profile = scan_project(self.workspace)
        self.assertTrue(profile["has_source"])
        self.assertIn("React", profile["frameworks"])
        self.assertIn("TypeScript", profile["frameworks"])
        self.assertIn("Vitest", profile["frameworks"])
        self.assertTrue(profile["conventions"]["typescript"])
        self.assertEqual(profile["conventions"]["test_framework"], "Vitest/Jest")
        self.assertEqual(profile["structure"]["source_dirs"], ["src"])
        self.assertEqual(profile["package_manager"], "npm")
        self.assertEqual(profile["commands"]["test"], "vitest")

    def test_framework_is_not_detected_from_a_readme(self):
        self.write("README.md", "# Proyecto\n\nUsamos React, Next.js y Tailwind.\n")
        profile = scan_project(self.workspace)
        self.assertEqual(profile["frameworks"], [])
        self.assertFalse(profile["has_source"])

    def test_skips_node_modules_venv_and_binary_files(self):
        self.write("src/app.py", "print('ok')\n")
        self.write("node_modules/paquete/index.js", "alert(1)\n")
        self.write(".venv/lib/paquete.py", "print('oculto')\n")
        (self.project / "logo.png").write_bytes(b"\x89PNG\x00\x00")
        profile = scan_project(self.workspace)
        self.assertEqual(profile["source_files"], 1)
        self.assertNotIn("paquete", json.dumps(profile))
        self.assertNotIn("logo.png", [item["name"] for item in profile["languages"]])

    def test_profile_does_not_store_env_contents_or_secrets(self):
        self.write(".env", "OPENAI_API_KEY=sk-very-secret\n")
        self.write("src/app.py", "print('ok')\n")
        profile = scan_project(self.workspace)
        encoded = json.dumps(profile, ensure_ascii=False)
        self.assertNotIn("sk-very-secret", encoded)
        self.assertNotIn(".env", encoded)

    def test_ensure_caches_and_refreshes_when_manifest_changes(self):
        self.write("requirements.txt", "flask\n")
        first = ensure(self.ledger, self.workspace)
        self.assertFalse(first["cached"])
        second = ensure(self.ledger, self.workspace)
        self.assertTrue(second["cached"])
        self.write("requirements.txt", "fastapi\npytest\n")
        third = ensure(self.ledger, self.workspace)
        self.assertFalse(third["cached"])
        self.assertIn("FastAPI", third["frameworks"])
        self.assertIn("pytest", third["frameworks"])

    def test_fingerprint_changes_with_manifest(self):
        manifest = self.write("package.json", '{"name":"a"}')
        before = fingerprint(self.workspace)
        manifest.write_text('{"name":"b","dependencies":{"react":"19"}}', encoding="utf-8")
        after = fingerprint(self.workspace)
        self.assertNotEqual(before, after)

    def test_summary_keeps_the_essential_fields(self):
        self.write("pyproject.toml", '[project]\nname="demo"\ndependencies=["pytest"]\n')
        self.write("src/demo/main.py", "print('ok')\n")
        profile = scan_project(self.workspace)
        small = summary(profile)
        self.assertEqual(small["name"], "demo")
        self.assertTrue(small["has_source"])
        self.assertEqual(small["languages"], ["Python"])
        self.assertEqual(small["conventions"]["test_framework"], "pytest")
        self.assertEqual(small["digest"], profile["digest"])
