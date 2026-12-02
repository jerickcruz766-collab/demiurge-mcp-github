"""Install the project-scoped Codex adapter and handle its lifecycle events."""

import json
import os
import re
import shlex
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .integration import client_config
from .workspace import Workspace, context_report, track_event


def hook_command(executable: str, root: Path) -> str:
    arguments = [executable, "-m", "demiurge", "project-event", "--project-root", str(root)]
    if os.name == "nt":
        return "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in arguments)
    return shlex.join(arguments)


def write_if_current(path: Path, previous: str, updated: str) -> None:
    if previous == updated:
        return
    # Avoid overwriting edits made since reading the project's configuration.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(updated)
    try:
        if path.is_symlink() or (path.read_text(encoding="utf-8") if path.exists() else "") != previous:
            raise FileExistsError(f"Cambió la configuración en {path.name}. Vuelve a ejecutar la instalación.")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def install_codex_project(workspace: Workspace, python: str | None = None) -> tuple[Path, Path]:
    directory = workspace.root / ".codex"
    config, hooks = directory / "config.toml", directory / "hooks.json"
    if any(path.is_symlink() or path.resolve() != path for path in (directory, config, hooks)):
        raise ValueError("La configuración debe estar dentro de la carpeta del proyecto.")
    previous = config.read_text(encoding="utf-8") if config.exists() else ""
    snippet = client_config("codex", python, project_root=workspace.root)
    if snippet in previous:
        updated = previous
    elif (re.search(r"(?im)^\s*['\"]?mcp_servers['\"]?\s*=", previous)
          or ("mcp_servers" in previous and re.search(r"\bdemiurge\b", previous, re.IGNORECASE))):
        raise FileExistsError("El proyecto ya tiene una configuración de Demiurge distinta en .codex/config.toml.")
    else:
        updated = (previous.rstrip() + "\n\n" if previous.strip() else "") + snippet

    prior_hooks = hooks.read_text(encoding="utf-8") if hooks.exists() else ""
    document = json.loads(prior_hooks) if prior_hooks.strip() else {"hooks": {}}
    if not isinstance(document, dict) or not isinstance(document.get("hooks", {}), dict):
        raise ValueError("La configuración de hooks existente no tiene el formato esperado.")
    command = hook_command(python or sys.executable, workspace.root)
    hook_map = document.setdefault("hooks", {})
    for event, matcher in (("SessionStart", "startup|resume"), ("PostToolUse", "^Bash$")):
        groups = hook_map.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"El evento {event} no contiene una lista de hooks.")
        group = {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": 5}]}
        if group not in groups:
            if any(isinstance(item, dict) and "demiurge" in json.dumps(item) and "project-event" in json.dumps(item)
                   for item in groups):
                raise FileExistsError(f"El proyecto ya tiene otro hook de Demiurge para {event}.")
            groups.append(group)
    new_hooks = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    directory.mkdir(exist_ok=True)
    write_if_current(config, previous, updated)
    write_if_current(hooks, prior_hooks, new_hooks)
    return config, hooks


def handle_project_event(workspace: Workspace, payload: object) -> dict | None:
    if not isinstance(payload, dict) or not workspace.includes(payload.get("cwd")):
        return None
    event = payload.get("hook_event_name")
    if event == "PostToolUse":
        track_event(workspace, payload)
    elif event == "SessionStart" and payload.get("source") in ("startup", "resume"):
        if not (workspace.memory_directory() / "ledger.sqlite3").is_file():
            return None
        report = context_report(workspace.store(), workspace)
        if report["recent_test_history"]:
            counts = report["test_episodes"]
            return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": (
                f"Demiurge conserva el historial de pruebas de la carpeta activa ({counts}). "
                "Si son pertinentes para esta tarea, consulta workspace_context. "
                "Aprovecha las comprobaciones normales del trabajo actual."
            )}}
    return None
