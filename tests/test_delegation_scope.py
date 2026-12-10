import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger, Profile
from demiurge.workflow import Requirement, Specification, WorkItem, WorkPlan, get_delegation_scope, project_workflow


class DelegationScopeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from mcp.server.fastmcp.exceptions import ToolError
        except ImportError:
            self.skipTest("Install the optional MCP extra to test confirmation.")
        from demiurge.mcp_server import create_server

        self.tool_error = ToolError
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name))
        self.ledger.save_profile(Profile("ollama", "qwen-test", True))
        self.server = create_server(self.ledger)
        self.wf_name = "test-feature"
        spec = Specification("Build a simple API", [Requirement("Must have GET /health", "Returns 200 OK")])
        plan = WorkPlan("Use Flask", [WorkItem("Set up server", [1])])
        saved = project_workflow(self.ledger, self.wf_name, "specify", specification=spec)
        planned = project_workflow(self.ledger, self.wf_name, "plan", revision=saved["revision"], plan=plan)
        self.revision = planned["revision"]

    async def preview(self, **options):
        arguments = {"name": self.wf_name, "revision": self.revision, "task_id": 1, "requirement_id": 1, **options}
        _, result = await self.server.call_tool("confirm_delegation", arguments)
        return result

    async def test_success_flow(self):
        result = await self.preview(evidence="Server is running")
        self.assertEqual(result["scope"], {
            "goal": "Build a simple API", "requirement": "Must have GET /health", "evidence": "Server is running",
        })
        self.assertEqual((result["revision"], result["task_id"], result["requirement_id"]), (self.revision, 1, 1))
        self.assertEqual((result["provider"], result["model"]), ("ollama", "qwen-test"))
        self.assertEqual(result["external_requests"], 0)
        different = await self.preview(evidence="Server returns 200")
        self.assertNotEqual(result["confirmation_token"], different["confirmation_token"])
        self.assertEqual(self.ledger.status()["today"], [])

    async def test_credential_leak(self):
        secret = "sk-1234567890abcdef"
        with self.assertRaisesRegex(self.tool_error, "Quita la credencial") as failure:
            await self.preview(evidence=f"Key is {secret}")
        self.assertNotIn(secret, str(failure.exception))

    async def test_obsolete_revision(self):
        with self.assertRaisesRegex(self.tool_error, "La revisión ha avanzado"):
            await self.preview(revision=self.revision - 1)

    async def test_invalid_requirement_link(self):
        with self.assertRaisesRegex(self.tool_error, "no está vinculado"):
            await self.preview(requirement_id=99)

    async def test_scope_uses_the_inner_workflow_of_the_mcp_response(self):
        _, report = await self.server.call_tool("development_workflow", {"name": self.wf_name, "details": True})
        snapshot = report["workflow"]
        self.assertEqual(get_delegation_scope(snapshot, 1, 1)["requirement"], "Must have GET /health")
        with self.assertRaisesRegex(ValueError, r"resultado\['workflow'\]"):
            get_delegation_scope({"workflow": snapshot}, 1, 1)

        spec_only = project_workflow(self.ledger, self.wf_name, "status", 1, details=True)["workflow"]
        with self.assertRaisesRegex(ValueError, "no tiene un plan guardado"):
            get_delegation_scope(spec_only, 1, 1)


if __name__ == "__main__":
    unittest.main()
