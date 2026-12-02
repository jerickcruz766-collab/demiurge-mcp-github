"""Observe real unittest output and verify isolation through two stdio servers."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from nested_learning_replay import call


@asynccontextmanager
async def connect(home, root):
    settings = StdioServerParameters(command=sys.executable, env={"DEMIURGE_HOME": str(home)},
                                     args=["-m", "demiurge", "mcp", "--project-root", str(root)])
    async with stdio_client(settings) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            yield session


def observe_normal_test(home, root, expected):
    env = {**os.environ, "DEMIURGE_HOME": str(home)}
    install = [sys.executable, "-m", "demiurge", "install-project", "--project-root", str(root)]
    subprocess.run(install, env=env, check=True, capture_output=True)
    fixture = root / "test_example.py"
    fixture.write_text("import unittest\n\nclass Example(unittest.TestCase):\n"
                       f"    def test_task(self): self.assertTrue({expected!r})\n", encoding="utf-8")
    proof = subprocess.run([sys.executable, "-m", "unittest"], cwd=root, env=env, capture_output=True, text=True)
    assert (proof.returncode == 0) == expected
    hook = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(root), "session_id": "controlled",
            "tool_input": {"command": "python -m unittest"}, "tool_use_id": "test-1", "tool_response": proof.stderr}
    command = [sys.executable, "-m", "demiurge", "project-event", "--project-root", str(root)]
    for _ in range(2):
        handled = subprocess.run(command, env=env, input=json.dumps(hook), text=True, capture_output=True, check=True)
        assert not handled.stdout


async def run(connector=connect):
    results = []
    with tempfile.TemporaryDirectory() as path:
        directory = Path(path)
        home = directory / "fixture-local"
        for parent, passed in [("primera", True), ("segunda", False)]:
            root = directory / parent / "Proyecto de prueba"
            root.mkdir(parents=True)
            await asyncio.to_thread(observe_normal_test, home, root, passed)
            async with connector(home, root) as session:
                report = await call(session, "workspace_context")
                memory = await call(session, "brain_memory", context="pruebas-proyecto", cues=["runner-unittest"])
                assert report["test_episodes"] == memory["episodes"] == 1
                assert bool(report["recent_test_history"][0]["passed"]) == passed
                assert report["recent_test_history"][0]["evidence"] == "runner-report"
                assert report["external_requests"] == 0
                results.append(report["project"])
    assert results[0] != results[1]
    print("Dos carpetas homónimas · un resultado aprobado y un fallo en memorias separadas.")
    print("Las llamadas duplicadas no crearon episodios adicionales. Consultas externas: 0.")


if __name__ == "__main__":
    asyncio.run(run())
