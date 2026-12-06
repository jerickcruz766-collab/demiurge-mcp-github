"""Tests for the swarm MCP tools (spec 003, T207)."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from demiurge.ledger import Ledger
from demiurge.mcp_server import create_server


class SwarmToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name))
        self.server = create_server(self.ledger)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, **arguments):
        arguments.setdefault("project", "test")
        async def run():
            return await self.server.call_tool(name, arguments)
        result = asyncio.run(run())
        if isinstance(result, tuple):
            return result[1]
        return result

    def test_tools_registered(self):
        async def names():
            return {tool.name for tool in await self.server.list_tools()}
        registered = asyncio.run(names())
        for name in ("swarm_create", "swarm_post", "swarm_status", "swarm_step"):
            self.assertIn(name, registered)

    def test_create_post_status_step_roundtrip(self):
        created = self.call("swarm_create", goal="publicar la web",
                            workers=["revisor", "docs"], budget_turns=2)
        swarm_id = created["swarm_id"]
        self.assertEqual(created["external_requests"], 0)
        self.assertIn("revisor", created["neurons"])

        posted = self.call("swarm_post", swarm_id=swarm_id, sender="coordinador",
                           recipient="revisor", kind="brief", payload={"task": "revisar"})
        self.assertGreater(posted["activation"], 0.0)
        self.assertEqual(posted["external_requests"], 0)

        status = self.call("swarm_status", swarm_id=swarm_id)
        self.assertEqual(status["goal"], "publicar la web")
        self.assertEqual(status["status"], "open")
        self.assertEqual(status["turns"], 0)
        self.assertIn("revisor", status["neurons"])

        step = self.call("swarm_step", swarm_id=swarm_id)
        self.assertEqual(step["turn"], 1)
        self.assertIn(step["decision"], {"dispatch", "probe", "stop"})
        self.assertEqual(step["external_requests"], 0)

    def test_unknown_board_is_rejected(self):
        with self.assertRaises(ToolError):
            self.call("swarm_status", swarm_id="no-existe")

    def test_duplicate_workers_rejected(self):
        with self.assertRaises(ToolError):
            self.call("swarm_create", goal="x", workers=["a", "a"])

    def test_board_stops_and_rejects_more_steps(self):
        created = self.call("swarm_create", goal="x", workers=["revisor"], budget_turns=1)
        swarm_id = created["swarm_id"]
        self.call("swarm_step", swarm_id=swarm_id)
        if self.call("swarm_status", swarm_id=swarm_id)["status"] == "open":
            self.assertEqual(self.call("swarm_step", swarm_id=swarm_id)["stop_reason"], "budget")
        self.assertNotEqual(self.call("swarm_status", swarm_id=swarm_id)["status"], "open")


if __name__ == "__main__":
    unittest.main()
