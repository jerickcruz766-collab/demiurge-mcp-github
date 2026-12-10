"""Tests for the deterministic offline brain."""

import unittest
from unittest.mock import patch

from demiurge.brain import BrainPlan, TemplateBrain


class TemplateBrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = TemplateBrain()

    def test_is_always_available_and_named_template(self):
        self.assertTrue(self.brain.available())
        self.assertEqual(self.brain.name, "template")

    def test_plan_is_deterministic_and_has_acceptance(self):
        first = self.brain.plan("  Crear una landing para mi taller ", "web")
        second = self.brain.plan("Crear una landing para mi taller", "web")
        self.assertEqual(first, second)
        self.assertEqual(first.task_type, "web")
        self.assertIn("index.html", first.artifacts)
        self.assertTrue(first.acceptance)
        self.assertTrue(first.limits)

    def test_auto_defaults_to_web(self):
        self.assertEqual(self.brain.plan("Una página", "auto").task_type, "web")

    def test_unknown_task_type_fails_loudly(self):
        with self.assertRaises(ValueError):
            self.brain.plan("Algo", "otro")

    def test_secret_goal_is_rejected(self):
        with self.assertRaises(ValueError):
            self.brain.plan("Usa sk-" + "a" * 20)

    def test_empty_goal_is_rejected(self):
        with self.assertRaises(ValueError):
            self.brain.plan("   ")

    def test_web_draft_has_no_external_resources(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("no network")):
            draft = self.brain.draft(self.brain.plan("Mi taller", "web"))
        self.assertEqual(set(draft.files), {"index.html", "style.css", "app.js"})
        combined = "\n".join(draft.files.values())
        self.assertNotIn("http://", combined)
        self.assertNotIn("https://", combined)
        self.assertNotIn("<script src=\"http", combined)
        self.assertIn("app.js", draft.files["index.html"])

    def test_web_draft_escapes_the_goal(self):
        draft = self.brain.draft(self.brain.plan("<script>alert(1)</script>", "web"))
        self.assertNotIn("<script>alert(1)</script>", draft.files["index.html"])
        self.assertIn("&lt;script&gt;", draft.files["index.html"])

    def test_data_draft_uses_stdlib_only(self):
        draft = self.brain.draft(self.brain.plan("Resumir un CSV", "data"))
        self.assertIn("analysis.py", draft.files)
        self.assertIn("import csv", draft.files["analysis.py"])
        self.assertNotIn("pandas", draft.files["analysis.py"])

    def test_design_and_general_drafts(self):
        design = self.brain.draft(self.brain.plan("Revisar la interfaz", "design"))
        general = self.brain.draft(self.brain.plan("Ordenar el trabajo", "general"))
        self.assertIn("design-notes.md", design.files)
        self.assertIn("README.md", general.files)

    def test_draft_requires_a_plan(self):
        with self.assertRaises(ValueError):
            self.brain.draft({"goal": "x"})  # type: ignore[arg-type]

    def test_plan_type_is_stable(self):
        self.assertIsInstance(self.brain.plan("Una página", "web"), BrainPlan)


if __name__ == "__main__":
    unittest.main()
