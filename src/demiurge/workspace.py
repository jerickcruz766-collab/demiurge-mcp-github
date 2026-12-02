"""Bind memory to an installed folder and consume routine test evidence."""

import hashlib
import os
import re
import shlex
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .cognition import capture
from .ledger import Ledger
from .learning import is_paused

TEST_CONTEXT = "pruebas-proyecto"
TEST_RESULT = "prueba-superada"
TEST_FLAGS = {"-q", "-v", "-vv", "-vvv", "-s", "-x", "--quiet", "--verbose", "--color=no", "--all"}


@dataclass(frozen=True)
class Workspace:
    root: Path
    identity: str

    @classmethod
    def bind(cls, folder: Path | str) -> "Workspace":
        supplied = Path(folder).expanduser()
        root = supplied.resolve(strict=True)
        if not root.is_dir() or root == Path(root.anchor) or root == Path.home().resolve():
            raise ValueError("Selecciona la carpeta de un proyecto.")
        fingerprint = os.path.normcase(str(root)).encode()
        return cls(root, "proyecto-" + hashlib.sha256(fingerprint).hexdigest()[:24])

    def memory_directory(self, ledger: Ledger | None = None) -> Path:
        parent = ledger.path.parent if ledger else Ledger.default_directory()
        return parent / "projects" / self.identity

    def store(self, ledger: Ledger | None = None) -> Ledger:
        return Ledger(self.memory_directory(ledger))

    def includes(self, directory: object) -> bool:
        if not isinstance(directory, str) or not directory or len(directory) > 4096:
            return False
        try:
            path = Path(directory)
            return path.is_absolute() and path.is_dir() and path.resolve(strict=True).is_relative_to(self.root)
        except (OSError, RuntimeError, ValueError):
            return False


def test_runner(command: object, workspace: Workspace, directory: str) -> str | None:
    """Recognize simple test invocations, ignoring compositions and path overrides."""
    if not isinstance(command, str) or len(command) > 300 or any(ch in command for ch in "\r\n;&|<>`$"):
        return None
    try:
        parts = [word.strip('"\'') for word in shlex.split(command, posix=False)]
    except ValueError:
        return None
    if not parts:
        return None
    name, *args = parts
    name = name.replace("\\", "/").rsplit("/", 1)[-1].casefold().removesuffix(".exe").removesuffix(".cmd")
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?|py", name) and args[:1] == ["-m"] and len(args) >= 2:
        name, args = args[1], args[2:]
    if name in ("pytest", "unittest"):
        if name == "unittest" and args[:1] == ["discover"]:
            args = args[1:]
        for arg in args:
            if arg in TEST_FLAGS:
                continue
            target = arg.split("::", 1)[0]
            if not re.fullmatch(r"[\w./\\-]+", target) or target.startswith("-"):
                return None
            path = Path(target)
            if path.is_absolute() or path.drive or ".." in path.parts:
                return None
            if not (Path(directory) / path).resolve().is_relative_to(workspace.root):
                return None
        return name
    if name in ("npm", "pnpm", "yarn", "bun") and args == ["test"]:
        return name
    if name in ("go", "cargo", "dotnet") and args[:1] == ["test"]:
        return name if all(arg in TEST_FLAGS or (name == "go" and arg == "./...") for arg in args[1:]) else None
    return None


def test_outcome(runner: str, value: object) -> tuple[bool, str] | None:
    if isinstance(value, dict):
        if any(value.get(field) for field in ("session_id", "timed_out", "interrupted")):
            return None
        code = value.get("exit_code")
        if type(code) is int and 0 <= code <= 125:
            return code == 0, "exit-status"
    if not isinstance(value, str) or len(value) > 64_000:
        return None
    # Some clients provide only stdout. Accept a runner's canonical footer as a report,
    # separately from a process exit status. Never infer from an empty response or an arbitrary line.
    lines = value.strip().splitlines()[-6:]
    if runner == "unittest" and len(lines) >= 2 and any(re.fullmatch(r"Ran [1-9]\d* tests? in [\d.]+s", line) for line in lines[:-1]):
        if re.fullmatch(r"OK(?: \([^\n]+\))?", lines[-1]):
            return True, "runner-report"
        if re.fullmatch(r"FAILED \([^\n]+\)", lines[-1]):
            return False, "runner-report"
    if runner == "pytest" and lines:
        footer = lines[-1].strip("= ")
        status = re.fullmatch(r"([\d, a-z]+) in \d+(?:\.\d+)?s(?: \(\d+:\d+:\d+\))?", footer)
        if status:
            counts = dict((word, int(count)) for count, word in re.findall(r"(\d+) ([a-z]+)", status[1]))
            if counts.get("failed") or counts.get("error") or counts.get("errors"):
                return False, "runner-report"
            if counts.get("passed"):
                return True, "runner-report"
    return None


def track_event(workspace: Workspace, payload: object, store: Ledger | None = None) -> bool:
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "PostToolUse" or payload.get("tool_name") != "Bash":
        return False
    if payload.get("tool_target_is_remote"):
        return False
    arguments = payload.get("tool_input")
    if not isinstance(arguments, dict):
        return False
    directory = arguments.get("workdir") or payload.get("cwd")
    if not workspace.includes(directory):
        return False
    runner = test_runner(arguments.get("command"), workspace, directory)
    if not runner:
        return False
    tool_id, session = payload.get("tool_use_id"), payload.get("session_id")
    if not all(isinstance(item, str) and 1 <= len(item) <= 256 for item in (tool_id, session)):
        return False
    outcome = test_outcome(runner, payload.get("tool_response"))
    if outcome is None:
        return False
    passed, kind = outcome
    episode = hashlib.sha256(f"{session}\0{tool_id}".encode()).hexdigest()[:32]
    cues = sorted([f"runner-{runner}", kind])
    data = {"cues": cues, "results": {TEST_RESULT: passed}}
    store = store or workspace.store()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if is_paused(db, workspace.identity):
            return False
        earlier = db.execute("SELECT 1 FROM workspace_test_events WHERE event=?", (episode,)).fetchone()
        if earlier:
            return False
        capture(db, workspace.identity, TEST_CONTEXT, "test-hook", episode, data)
        db.execute("INSERT INTO workspace_test_events VALUES (?, ?, ?, ?, ?)",
                   (episode, runner, kind, int(passed), datetime.now(timezone.utc).isoformat()))
    return True


def context_report(store: Ledger, workspace: Workspace) -> dict[str, object]:
    with store.connect() as db:
        db.execute("BEGIN")
        paused = is_paused(db, workspace.identity)
        history = [] if paused else [dict(zip(("runner", "evidence", "passed", "observed_at"), row))
                                     for row in db.execute("""
            SELECT runner, evidence, passed, observed_at FROM workspace_test_events ORDER BY rowid DESC LIMIT 3
        """)]
        total = 0 if paused else db.execute("SELECT COUNT(*) FROM workspace_test_events").fetchone()[0]
    return {"status": "paused" if paused else "bound", "folder": workspace.root.name, "project": workspace.identity,
            "test_episodes": total, "recent_test_history": history, "external_requests": 0}
