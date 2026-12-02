import asyncio
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from demiurge.ledger import Ledger, Profile
from demiurge.mcp_server import create_server
from demiurge.workflow import (
    Requirement, Specification, WorkItem, WorkPlan,
    project_workflow, DelegationAdvice, Verification
)


class TestT003T004(unittest.IsolatedAsyncioTestCase):
    """Tests for T003 (send_delegation) and T004 (advice recovery and verify)."""

    def setUp(self):
        # Use a permanent directory to avoid temp file permission issues
        self.test_dir = Path("test_t003_t004_run")
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)
        self.test_dir.mkdir()

        self.ledger = Ledger(self.test_dir)
        self.ledger.save_profile(Profile("ollama", "qwen-test", True))
        self.server = create_server(self.ledger)
        self.wf_name = "test-feature"

        spec = Specification(
            "Build a simple API",
            [Requirement("Must have GET /health", "Returns 200 OK")]
        )
        plan = WorkPlan("Use Flask", [WorkItem("Set up server", [1])])
        saved = project_workflow(self.ledger, self.wf_name, "specify", specification=spec)
        planned = project_workflow(self.ledger, self.wf_name, "plan", revision=saved["revision"], plan=plan)
        self.revision = planned["revision"]

    def tearDown(self):
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)

    async def get_confirmation_token(self, revision: int, evidence: str = "Server is running") -> str:
        """Helper to get a confirmation token for a given revision."""
        result = await self.server.call_tool("confirm_delegation", {
            "name": self.wf_name,
            "revision": revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": evidence,
        })
        return result[1]["confirmation_token"]

    def count_provider_attempts(self, provider: str) -> int:
        """Count attempts for a provider in the ledger."""
        status = self.ledger.status()
        for row in status.get("today", []):
            if row["provider"] == provider:
                return row["attempts"]
        return 0

    async def test_changed_reasoning_requires_a_new_delegation_preview(self):
        self.ledger.disable("ollama")
        profile = Profile("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", True)
        self.ledger.save_profile(profile)
        token = await self.get_confirmation_token(self.revision)
        self.assertTrue(self.ledger.set_model(profile, profile.model, "off"))
        with self.assertRaisesRegex(Exception, "Token de confirmación inválido"):
            await self.server.call_tool("send_delegation", {
                "name": self.wf_name, "revision": self.revision,
                "task_id": 1, "requirement_id": 1, "evidence": "Server is running",
                "confirmation_token": token, "use_simulated_provider": True,
            })
        self.assertEqual(self.count_provider_attempts("nvidia"), 0)

    async def test_send_delegation_simulated_provider(self):
        """T003: Send delegation with simulated provider validates approval, revision, and single request."""
        token = await self.get_confirmation_token(self.revision)
        attempts_before = self.count_provider_attempts("proveedor-a")

        result = await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })

        self.assertEqual(result[1]["status"], "sent")
        self.assertEqual(result[1]["provider"], "simulated")
        self.assertEqual(result[1]["external_requests"], 0)
        self.assertIn("Consejo técnico", result[1]["advice"])
        self.assertIn("Prueba propuesta", result[1]["proposed_test"])
        new_revision = result[1]["revision"]
        self.assertEqual(new_revision, self.revision + 1)
        # Provider attempt should be recorded
        attempts_after = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after, attempts_before + 1)

    async def test_send_delegation_idempotent_exact_repeat(self):
        """T003: Exact repeat of same confirmation returns stored result with zero additional provider calls."""
        token = await self.get_confirmation_token(self.revision)

        # First send
        result1 = await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })
        self.assertEqual(result1[1]["status"], "sent")
        attempts_after_first = self.count_provider_attempts("proveedor-a")

        # Exact repeat with SAME token, SAME revision, SAME evidence
        result2 = await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,  # Same revision!
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",  # Same evidence!
            "confirmation_token": token,  # Same token!
            "use_simulated_provider": True,
        })
        self.assertEqual(result2[1]["status"], "already_sent")
        self.assertEqual(result2[1]["revision"], result1[1]["revision"])  # No revision advance
        self.assertEqual(result2[1]["advice"], result1[1]["advice"])
        self.assertEqual(result2[1]["proposed_test"], result1[1]["proposed_test"])
        # Zero additional provider calls
        attempts_after_repeat = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after_repeat, attempts_after_first, "Idempotent repeat must not call provider")

    async def test_send_delegation_invalid_token(self):
        """T003: Invalid confirmation token is rejected before provider call."""
        token = await self.get_confirmation_token(self.revision)
        invalid_token = token[:-1] + ("a" if token[-1] != "a" else "b")
        attempts_before = self.count_provider_attempts("proveedor-a")

        with self.assertRaisesRegex(Exception, "Token de confirmación inválido"):
            await self.server.call_tool("send_delegation", {
                "name": self.wf_name,
                "revision": self.revision,
                "task_id": 1,
                "requirement_id": 1,
                "evidence": "Server is running",
                "confirmation_token": invalid_token,
                "use_simulated_provider": True,
            })
        # No provider call should have been made
        attempts_after = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after, attempts_before)

    async def test_send_delegation_obsolete_revision(self):
        """T003: Obsolete revision is rejected before provider call."""
        token = await self.get_confirmation_token(self.revision)

        # First send advances revision
        await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })
        new_revision = self.revision + 1
        attempts_after_first = self.count_provider_attempts("proveedor-a")

        # Get a NEW token at the new revision
        new_token = await self.get_confirmation_token(new_revision)

        # Try to use the NEW token at the OLD revision - should fail
        with self.assertRaisesRegex(Exception, "La revisión ha avanzado"):
            await self.server.call_tool("send_delegation", {
                "name": self.wf_name,
                "revision": self.revision,  # Obsolete!
                "task_id": 1,
                "requirement_id": 1,
                "evidence": "Server is running",
                "confirmation_token": new_token,  # New token for new revision
                "use_simulated_provider": True,
            })
        # No additional provider call
        attempts_after_retry = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after_retry, attempts_after_first)

    async def test_send_delegation_modified_scope_rejected(self):
        """T003: Modified evidence (scope) with same token is rejected - token won't match."""
        token = await self.get_confirmation_token(self.revision)
        attempts_before = self.count_provider_attempts("proveedor-a")

        # Same token but different evidence - token verification fails
        with self.assertRaisesRegex(Exception, "Token de confirmación inválido"):
            await self.server.call_tool("send_delegation", {
                "name": self.wf_name,
                "revision": self.revision,
                "task_id": 1,
                "requirement_id": 1,
                "evidence": "Different evidence",  # Changed!
                "confirmation_token": token,
                "use_simulated_provider": True,
            })
        attempts_after = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after, attempts_before)

    async def test_send_delegation_concurrent_calls_single_provider_call(self):
        """T003: Two simultaneous calls with same confirmation - provider called exactly once."""
        token = await self.get_confirmation_token(self.revision)
        attempts_before = self.count_provider_attempts("proveedor-a")

        # Fire two concurrent calls with same confirmation
        async def send_once():
            return await self.server.call_tool("send_delegation", {
                "name": self.wf_name,
                "revision": self.revision,
                "task_id": 1,
                "requirement_id": 1,
                "evidence": "Server is running",
                "confirmation_token": token,
                "use_simulated_provider": True,
            })

        results = await asyncio.gather(send_once(), send_once(), return_exceptions=True)
        
        # Both should succeed (one "sent", one "already_sent")
        successes = [r for r in results if not isinstance(r, Exception) and r[1]["status"] in ("sent", "already_sent")]
        self.assertEqual(len(successes), 2, "Both concurrent calls should succeed")
        
        # Exactly one should be "sent", one "already_sent"
        statuses = [r[1]["status"] for r in successes]
        self.assertEqual(statuses.count("sent"), 1, "Exactly one call should be 'sent'")
        self.assertEqual(statuses.count("already_sent"), 1, "Exactly one call should be 'already_sent'")
        
        # Provider should be called exactly once (atomic reservation + post-reserve check)
        attempts_after = self.count_provider_attempts("proveedor-a")
        self.assertEqual(attempts_after, attempts_before + 1, 
            "Exactly one provider call should be made for concurrent requests with same confirmation")

    async def test_advice_recoverable_in_new_process(self):
        """T004: Delegation advice is recoverable in another process (new Ledger instance)."""
        token = await self.get_confirmation_token(self.revision)

        await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })
        new_revision = self.revision + 1

        # Create new ledger instance (simulating another process/MCP session)
        ledger2 = Ledger(self.test_dir)
        status = project_workflow(ledger2, self.wf_name, "status", revision=new_revision)

        self.assertIn("delegation_advice", status)
        advice = status["delegation_advice"]
        self.assertEqual(advice["task"], 1)
        self.assertEqual(advice["requirement"], 1)
        self.assertEqual(advice["provider"], "simulated")
        self.assertIn("Consejo técnico", advice["advice"])
        self.assertIn("Prueba propuesta", advice["proposed_test"])

    async def test_verify_requires_observed_evidence(self):
        """T004: Verify operation requires observed evidence, advice alone is not enough."""
        token = await self.get_confirmation_token(self.revision)

        await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })
        new_revision = self.revision + 1

        ledger2 = Ledger(self.test_dir)

        # Status should show ready, not verified (advice alone doesn't verify)
        status = project_workflow(ledger2, self.wf_name, "status", revision=new_revision)
        self.assertEqual(status["status"], "ready")

        # Verify with observed evidence passes
        verify_result = project_workflow(ledger2, self.wf_name, "verify", revision=new_revision, result=Verification(
            1, "passed", "Observed: Server returns 200 OK"
        ))
        self.assertEqual(verify_result["status"], "verified")

        # Verify with same evidence is idempotent
        verify_result2 = project_workflow(ledger2, self.wf_name, "verify", revision=verify_result["revision"], result=Verification(
            1, "passed", "Observed: Server returns 200 OK"
        ))
        self.assertEqual(verify_result["revision"], verify_result2["revision"])

        # Verify with new evidence advances revision
        verify_result3 = project_workflow(ledger2, self.wf_name, "verify", revision=verify_result["revision"], result=Verification(
            1, "passed", "Observed: Server returns 200 OK with JSON body"
        ))
        self.assertGreater(verify_result3["revision"], verify_result["revision"])

    async def test_advice_recoverable_in_second_mcp_process(self):
        """T004: Delegation advice is recoverable in a true second MCP process (subprocess)."""
        token = await self.get_confirmation_token(self.revision)

        result = await self.server.call_tool("send_delegation", {
            "name": self.wf_name,
            "revision": self.revision,
            "task_id": 1,
            "requirement_id": 1,
            "evidence": "Server is running",
            "confirmation_token": token,
            "use_simulated_provider": True,
        })
        new_revision = result[1]["revision"]

        # Spawn a true second MCP process (separate Python process)
        # that uses the same SQLite database - write result to temp file to avoid pipe issues
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False, dir=self.test_dir) as f:
            output_file = f.name

        script = f'''
import asyncio
import json
import sys
sys.path.insert(0, r"{Path.cwd() / "src"}")
from pathlib import Path
from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server

ledger = Ledger(Path(r"{self.test_dir}"))
server = create_server(ledger)

async def main():
    result = await server.call_tool("development_workflow", {{
        "name": "test-feature",
        "operation": "status",
        "revision": {new_revision}
    }})
    with open(r"{output_file}", "w", encoding="utf-8") as f:
        json.dump(result[1], f, ensure_ascii=False)

asyncio.run(main())
'''
        # Use subprocess.run instead of asyncio for better Windows compatibility
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd()),
            timeout=30
        )
        
        self.assertEqual(proc.returncode, 0, f"Subprocess failed: {proc.stderr}")
        
        # Read the result from the output file
        with open(output_file, 'r', encoding='utf-8') as f:
            import json
            result_data = json.load(f)
        
        self.assertIn("delegation_advice", result_data, "Second MCP process should recover delegation_advice")
        advice = result_data["delegation_advice"]
        self.assertEqual(advice["task"], 1)
        self.assertEqual(advice["requirement"], 1)
        self.assertEqual(advice["provider"], "simulated")
        self.assertIn("Consejo técnico", advice["advice"])
        self.assertIn("Prueba propuesta", advice["proposed_test"])

    async def test_quota_fallback_preserves_local_guidance(self):
        """T003: When quota is exhausted, local guidance still works."""
        # Fill up local quota
        for _ in range(5):  # REMOTE_RPM = 5
            self.ledger.reserve("ollama", remote=True)

        token = await self.get_confirmation_token(self.revision)

        # Real provider attempt fails gracefully (quota or connection)
        try:
            await self.server.call_tool("send_delegation", {
                "name": self.wf_name,
                "revision": self.revision,
                "task_id": 1,
                "requirement_id": 1,
                "evidence": "Server is running",
                "confirmation_token": token,
                "use_simulated_provider": False,
            })
        except Exception as e:
            # Expected to fail - quota or connection error
            pass

        # Local workflow status still works
        status = project_workflow(self.ledger, self.wf_name, "status", revision=self.revision)
        self.assertEqual(status["status"], "ready")
        self.assertIn("delegation_suggestion", status)


if __name__ == "__main__":
    unittest.main()
