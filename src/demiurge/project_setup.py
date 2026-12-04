"""Install the project-scoped Codex adapter and handle its lifecycle events."""

import json
import os
import re
import shlex
import sys
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile

from .integration import client_config
from .workspace import Workspace, context_report, track_event

CODEX_AGENTS = {
    "demiurge_plan_review": (
        "Revisa la cobertura de un plan de Demiurge y sus dependencias.",
        "Consulta development_workflow con operation=review y usa el nombre del plan que indique el coordinador. "
        "Devuelve requisitos sin cubrir, dependencias faltantes y hasta tres comprobaciones propuestas. "
        "Limita la actividad a consultas del flujo y a una respuesta al coordinador. Las propuestas quedan pendientes de aprobación.",
    ),
    "demiurge_evidence_review": (
        "Examina si la evidencia de Demiurge respalda el resultado declarado.",
        "Consulta la revisión indicada con development_workflow en operation=status y details=true. "
        "Distingue las observaciones de las hipótesis y señala qué verificación manual o repetición hace falta. "
        "Limita la actividad a consultas del flujo y a una respuesta al coordinador con el número de tarea y revisión.",
    ),
}
PROJECT_CLIENTS = ("codex", "opencode", "opencode-v2", "claude-code")
SKILL_HOME = {"codex": ".agents", "opencode": ".opencode", "opencode-v2": ".opencode", "claude-code": ".claude"}
PORTABLE_SKILLS = ("demiurge-plan", "demiurge-verificar", "demiurge-continuar")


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


def install_codex_agents(workspace: Workspace) -> tuple[Path, ...]:
    directory = workspace.root / ".codex" / "agents"
    profiles = {
        directory / (name + ".toml"): (
            f"name = {json.dumps(name)}\n"
            f"description = {json.dumps(description, ensure_ascii=False)}\n"
            f"developer_instructions = {json.dumps(instructions, ensure_ascii=False)}\n"
        ) for name, (description, instructions) in CODEX_AGENTS.items()
    }
    if any(path.resolve() != path or path.is_symlink() for path in (directory, *profiles)):
        raise ValueError("Los perfiles de Codex deben estar dentro de la carpeta del proyecto.")
    for path, content in profiles.items():
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise FileExistsError(f"El proyecto ya tiene un perfil distinto en {path.name}.")
    directory.mkdir(parents=True, exist_ok=True)
    for path, content in profiles.items():
        if not path.exists():
            write_if_current(path, "", content)
    return tuple(profiles)


def install_client_project(workspace: Workspace, client: str) -> tuple[Path, ...]:
    if client == "codex":
        return install_codex_project(workspace)
    filename = ".mcp.json" if client == "claude-code" else "opencode.json"
    root = workspace.root
    path = root / filename
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("La configuración debe estar dentro del proyecto.")
    if client.startswith("opencode") and (root / "opencode.jsonc").exists():
        raise ValueError(f"Integra la entrada con `demiurge mcp-config {client} --project-root .` en opencode.jsonc.")
    prior = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        source = prior.removeprefix("\ufeff")
        settings = json.loads(source) if source.strip() else {}
    except ValueError:
        raise ValueError(f"{filename} contiene comentarios o un formato distinto. Usa mcp-config para integrar el bloque.") from None
    if not isinstance(settings, dict):
        raise ValueError(f"{filename} debe contener un objeto JSON.")
    generated = json.loads(client_config(client, project_root=root))
    if client == "claude-code":
        servers = settings.setdefault("mcpServers", {})
        config = generated["mcpServers"]["demiurge"]
    else:
        mcp = settings.setdefault("mcp", {})
        if not isinstance(mcp, dict):
            raise ValueError("La sección mcp debe ser un objeto JSON.")
        v2 = client == "opencode-v2"
        legacy_present = any(isinstance(item, dict) and item.get("type") in ("local", "remote")
                             for key, item in mcp.items() if key != "servers")
        if (not v2 and "servers" in mcp) or (v2 and legacy_present):
            raise ValueError("El formato MCP existente pertenece a otra versión de OpenCode. Conserva esa versión o migra el archivo primero.")
        servers = mcp.setdefault("servers", {}) if v2 else mcp
        config = generated["mcp"]["servers"]["demiurge"] if v2 else generated["mcp"]["demiurge"]
    if not isinstance(servers, dict):
        raise ValueError("La sección de servidores debe ser un objeto JSON.")
    if "demiurge" in servers:
        if servers["demiurge"] != config:
            raise FileExistsError(f"Ya existe una entrada de Demiurge distinta en {filename}.")
        return (path,)
    servers["demiurge"] = config
    write_if_current(path, prior, json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    return (path,)


def install_project_skills(workspace: Workspace, client: str) -> tuple[Path, ...]:
    base = workspace.root / SKILL_HOME[client] / "skills"
    sources = files("demiurge").joinpath("skills")
    targets = {base / name / "SKILL.md": sources.joinpath(name, "SKILL.md").read_text(encoding="utf-8")
               for name in PORTABLE_SKILLS}
    for path, content in targets.items():
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Las skills deben quedar dentro del proyecto.")
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise FileExistsError(f"Ya existe una skill distinta en {path.parent.name}.")
    for path, content in targets.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            write_if_current(path, "", content)
    return tuple(targets)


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
