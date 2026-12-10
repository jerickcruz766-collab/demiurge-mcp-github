"""Subagente sin modelo propio.

Demiurge prepara el trabajo con un plan determinista y un borrador inicial. El agente
del cliente aporta el contenido creativo y lo devuelve por ``subagent_submit``. Demiurge
valida rutas y tamaños, escribe dentro del workspace, ejecuta comprobaciones locales y
emite un recibo. No usa red, claves ni un modelo local.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import hmac
import json
import os
import secrets
import stat
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .acceptance import GATE_VERSION
from .brain import BrainPlan, TemplateBrain
from .development import SECRET
from .ledger import Ledger
from .local_checks import LocalCheck, inspect_file, read_artifact, relative_check_path
from .project_profile import summary as profile_summary
from . import project_profile
from .receipts import build_receipt
from .workspace import Workspace

SUBAGENT_VERSION = 1
MAX_FILES = 6
MAX_FILE_BYTES = 64 * 1024
MAX_TOTAL_BYTES = 256 * 1024
MAX_ATTEMPTS = 3
MAX_NOTES = 5
MAX_NOTE_CHARS = 200
MAX_TARGET_DEPTH = 8
MAX_TARGET_PATH = 240
BLOCKED_PARTS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "dist", "build", "target",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".next", ".nuxt",
    ".svelte-kit", "coverage", "htmlcov", "vendor", "Pods", "obj",
}
BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production", "package-lock.json", "yarn.lock",
    "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "go.sum", "pyproject.toml",
    "package.json", "requirements.txt", "setup.py", "setup.cfg", "Cargo.toml",
    "go.mod", "Makefile", "Dockerfile", "docker-compose.yml",
}
RESERVED_BASENAMES = {
    "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6",
    "com7", "com8", "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6",
    "lpt7", "lpt8", "lpt9",
}
TARGET_EXTENSIONS = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".html", ".htm",
    ".css", ".scss", ".sass", ".less", ".md", ".mdx", ".json", ".jsonc", ".toml",
    ".yaml", ".yml", ".txt", ".cfg", ".ini", ".go", ".rs", ".java", ".kt", ".kts",
    ".cs", ".php", ".rb", ".swift", ".c", ".h", ".cpp", ".hpp", ".sql", ".sh",
    ".ps1", ".bat",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(files: dict[str, str]) -> str:
    return hashlib.sha256(_canonical(files).encode("utf-8")).hexdigest()


def _token(key: bytes, run_id: str, digest: str, profile_hash: str = "") -> str:
    if not isinstance(key, bytes) or not key:
        raise ValueError("Falta la clave local de confirmación.")
    payload = f"subagent\0{run_id}\0{digest}\0{profile_hash}"
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _is_link(info: os.stat_result) -> bool:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


def _safe_dir(root: Path, parts: tuple[str, ...]) -> Path:
    current = root
    for part in parts:
        current = current / part
        if current.exists():
            info = current.lstat()
            if _is_link(info):
                raise ValueError("La ruta contiene un enlace. Elige una carpeta normal del proyecto.")
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("La ruta intermedia no es una carpeta.")
        else:
            current.mkdir()
        if not current.resolve().is_relative_to(root):
            raise ValueError("La ruta sale de la carpeta del proyecto.")
    return current


def _snapshot_root(root: Path, run_id: str) -> Path:
    if not secrets.compare_digest(run_id[:4], "sub-") or len(run_id) != 20:
        raise ValueError("La ejecución no tiene un identificador válido.")
    if any(char not in "0123456789abcdef" for char in run_id[4:]):
        raise ValueError("La ejecución no tiene un identificador válido.")
    return _safe_dir(root, (".demiurge", "snapshots", run_id))


def _validate_notes(notes: list[str] | None) -> list[str]:
    if notes is None:
        return []
    if not isinstance(notes, list) or len(notes) > MAX_NOTES:
        raise ValueError(f"Incluye hasta {MAX_NOTES} notas.")
    result = []
    for note in notes:
        if not isinstance(note, str) or not note.strip():
            raise ValueError("Cada nota debe ser texto no vacío.")
        value = " ".join(note.split())
        if len(value) > MAX_NOTE_CHARS:
            raise ValueError(f"Cada nota puede tener hasta {MAX_NOTE_CHARS} caracteres.")
        if SECRET.search(value):
            raise ValueError("Quita las credenciales de las notas.")
        result.append(value)
    return result


def _resolve_mode(profile: dict, mode: str) -> tuple[str, str, str | None]:
    """Return (mode_resolved, reason, guided_task_type)."""
    if mode == "scaffold":
        return "scaffold", "Modo scaffold solicitado.", None
    if mode == "existing":
        return "existing", "Modo existing solicitado.", None
    if not profile.get("manifests") and not profile.get("has_source"):
        return "scaffold", "Workspace vacío: se usa el scaffold completo.", None
    if profile.get("manifests") and not profile.get("has_source"):
        frameworks = set(profile.get("frameworks", []))
        ui = {"React", "Next.js", "Vue", "Nuxt", "Svelte", "Astro", "Angular"}
        languages = {item.get("name") for item in profile.get("languages", [])}
        if frameworks & ui or "Python" in languages:
            return "scaffold_guided", "Manifiesto sin código: se evita imponer una estructura de UI.", "general"
        return "scaffold_guided", "Manifiesto sin código: scaffold mínimo coherente.", "web"
    return "existing", "Hay código o manifiestos con código: se usan objetivos explícitos.", None


def _project_plan(goal: str, targets: list[dict]) -> BrainPlan:
    artifacts = [str(target["path"]) for target in targets]
    if artifacts:
        steps = [
            "Revisar el contexto, la estructura y las convenciones del proyecto.",
            "Escribir exactamente los archivos declarados, sin salir de sus rutas.",
            "Ejecutar las comprobaciones locales y revisar el recibo.",
        ]
        acceptance = [
            "Los archivos declarados existen y son UTF-8 válido.",
            "Las comprobaciones locales pasan o dejan un bloqueo explícito.",
        ]
    else:
        steps = [
            "Revisar el contexto del proyecto y decidir qué archivos hacen falta.",
            "Volver a llamar a subagent_prepare con target_files relativos.",
            "Escribir los archivos declarados y ejecutar las comprobaciones.",
        ]
        acceptance = [
            "El encargo declara al menos un archivo dentro de una carpeta permitida.",
            "Las comprobaciones locales pasan o dejan un bloqueo explícito.",
        ]
    return BrainPlan(
        goal=goal,
        task_type="project",
        steps=steps,
        acceptance=acceptance,
        artifacts=artifacts,
        limits=[
            "Solo se escriben las rutas declaradas.",
            "No se ejecutan comandos del proyecto.",
            "El perfil se usa como contexto, no como permiso para salir del workspace.",
        ],
    )


def _validate_targets(workspace: Workspace, profile: dict, target_files: list[str]) -> list[dict]:
    if not isinstance(target_files, list) or not 1 <= len(target_files) <= MAX_FILES:
        raise ValueError(f"Declara entre 1 y {MAX_FILES} archivos objetivo.")
    structure = profile.get("structure", {})
    roots = set(structure.get("source_dirs", [])) | set(structure.get("test_dirs", []))
    roots.update(structure.get("components", []))
    if (workspace.root / "docs").is_dir() or "docs" in roots:
        roots.add("docs")
    roots.add("docs")
    seen: set[str] = set()
    targets: list[dict] = []
    for raw in target_files:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("Cada objetivo debe ser una ruta relativa de texto.")
        try:
            relative = relative_check_path(raw)
        except ValueError as error:
            raise ValueError(str(error)) from None
        name = relative.as_posix()
        if name != raw.replace("\\", "/"):
            raise ValueError("Usa rutas relativas con barras normales, sin prefijos.")
        if len(name) > MAX_TARGET_PATH:
            raise ValueError(f"La ruta {name} supera {MAX_TARGET_PATH} caracteres.")
        if len(relative.parts) > MAX_TARGET_DEPTH:
            raise ValueError(f"La ruta {name} supera {MAX_TARGET_DEPTH} niveles.")
        if name.casefold() in seen:
            raise ValueError(f"El objetivo {name} está repetido o difiere solo en mayúsculas.")
        seen.add(name.casefold())
        if relative.suffix.lower() not in TARGET_EXTENSIONS:
            raise ValueError(f"El tipo de archivo de {name} no está permitido.")
        if relative.stem.casefold() in RESERVED_BASENAMES:
            raise ValueError(f"{name} usa un nombre reservado de Windows.")
        if relative.name.casefold() in {item.casefold() for item in BLOCKED_NAMES}:
            raise ValueError(f"{name} es un archivo reservado del proyecto.")
        if any(part.casefold() in BLOCKED_PARTS for part in relative.parts):
            raise ValueError(f"{name} está dentro de una carpeta generada o reservada.")
        target = workspace.root / relative
        if target.parent.exists():
            for entry in target.parent.iterdir():
                if entry.name.casefold() == target.name.casefold() and entry.name != target.name:
                    raise ValueError(f"{name} colisiona con {entry.name} solo por mayúsculas y minúsculas.")
        if len(relative.parts) == 1:
            if name not in {"README.md", "CHANGELOG.md"}:
                if not (profile.get("has_source") and not structure.get("source_dirs")):
                    raise ValueError(f"{name} está en la raíz; usa una carpeta de código, pruebas o docs.")
        elif relative.parts[0] not in roots:
            raise ValueError(f"{name} no está dentro de una carpeta permitida del proyecto.")
        base_sha256 = None
        action = "create"
        if target.exists():
            if target.is_symlink():
                raise ValueError(f"{name} es un enlace; no se sobrescribe.")
            artifact = read_artifact(workspace.root, name)
            if artifact.problem:
                raise ValueError(f"{name}: {artifact.problem[1]}")
            action = "modify"
            base_sha256 = artifact.digest
        targets.append({"path": name, "action": action, "base_sha256": base_sha256})
    return targets


def _preview_diff(name: str, previous: str | None, content: str) -> str | None:
    if previous is None or previous == content:
        return None
    lines = list(difflib.unified_diff(
        previous.splitlines(), content.splitlines(),
        fromfile=f"a/{name}", tofile=f"b/{name}", lineterm="",
    ))
    if len(lines) > 200:
        lines = lines[:200] + ["... (diff truncado)"]
    return "\n".join(lines)


def _validate_files(
    files: object, artifacts: list[str],
) -> tuple[dict[str, str], dict[str, dict[str, object]]]:
    if not isinstance(files, dict) or not files:
        raise ValueError("Envía al menos un archivo.")
    if len(files) > MAX_FILES:
        raise ValueError(f"El subagente admite hasta {MAX_FILES} archivos.")
    normalized: dict[str, str] = {}
    for raw_name, content in files.items():
        if not isinstance(raw_name, str) or not isinstance(content, str):
            raise ValueError("Los archivos deben ser un mapa de rutas a texto.")
        try:
            relative = relative_check_path(raw_name)
        except ValueError as error:
            raise ValueError(str(error)) from None
        name = relative.as_posix()
        if name != raw_name.replace("\\", "/"):
            raise ValueError("Usa rutas relativas con barras normales, sin prefijos.")
        if name in normalized:
            raise ValueError(f"El archivo {name} está repetido.")
        normalized[name] = content

    missing = [name for name in artifacts if name not in normalized]
    extra = [name for name in normalized if name not in artifacts]
    if missing:
        raise ValueError("Faltan archivos declarados: " + ", ".join(missing) + ".")
    if extra:
        raise ValueError("Archivos no declarados: " + ", ".join(extra) + ".")

    meta: dict[str, dict[str, object]] = {}
    total = 0
    for name, content in normalized.items():
        if "\0" in content:
            raise ValueError(f"{name} contiene un byte nulo.")
        if any(ord(char) < 32 and char not in "\n\r\t" for char in content):
            raise ValueError(f"{name} contiene caracteres de control no permitidos.")
        if SECRET.search(content):
            raise ValueError(f"{name} contiene una posible credencial.")
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"{name} supera {MAX_FILE_BYTES} bytes.")
        total += len(data)
        meta[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if total > MAX_TOTAL_BYTES:
        raise ValueError(f"El conjunto supera {MAX_TOTAL_BYTES} bytes.")
    return normalized, meta


def _write_file(root: Path, run_id: str, name: str, content: str,
                target_meta: dict | None = None) -> dict[str, object]:
    relative = relative_check_path(name)
    parent = _safe_dir(root, relative.parts[:-1])
    target = parent / relative.name
    if not target.resolve(strict=False).is_relative_to(root):
        raise ValueError("La ruta sale de la carpeta del proyecto.")
    existed = target.exists()
    base_sha256 = target_meta.get("base_sha256") if target_meta else None
    action = target_meta.get("action") if target_meta else None
    if target_meta is not None:
        if action == "create" and existed:
            raise ValueError(f"{name} ya existe; vuelve a preparar el encargo para modificarlo.")
        if action == "modify" and not existed:
            raise ValueError(f"{name} desapareció desde el preview; vuelve a preparar el encargo.")
    saved = False
    if existed:
        info = target.lstat()
        if _is_link(info):
            raise ValueError(f"{name} es un enlace; no se sobrescribe.")
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{name} no es un archivo regular.")
        if info.st_size > 1024 * 1024:
            raise ValueError(f"{name} supera 1 MiB; no se sobrescribe sin una instantánea segura.")
        current = hashlib.sha256(target.read_bytes()).hexdigest()
        if base_sha256 is not None and not hmac.compare_digest(current, base_sha256):
            raise ValueError(f"{name} cambió desde el preview; vuelve a preparar el encargo.")
        snapshot = _snapshot_root(root, run_id) / relative
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_bytes(target.read_bytes())
        saved = True
    descriptor, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content.encode("utf-8"))
        os.replace(temporary, target)
    except OSError as error:
        raise ValueError(f"No se pudo escribir {name}: {error}.") from None
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass
    return {"existed": existed, "saved": saved, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()}


def _write_files(root: Path, run_id: str, files: dict[str, str],
                 targets: list[dict] | None = None) -> dict[str, dict[str, object]]:
    by_name = {str(item["path"]): item for item in (targets or [])}
    return {
        name: _write_file(root, run_id, name, content, by_name.get(name))
        for name, content in files.items()
    }


def _preview_meta(root: Path, files: dict[str, str], meta: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    """Add whether each file is new, overwritten, unchanged or blocked by the current disk."""
    for name in files:
        relative = relative_check_path(name)
        target = root / relative
        if not target.exists():
            meta[name]["action"] = "create"
            meta[name]["diff"] = None
            continue
        artifact = read_artifact(root, name)
        if artifact.problem:
            meta[name]["action"] = "blocked"
            meta[name]["diff"] = None
            continue
        meta[name]["current_sha256"] = artifact.digest
        meta[name]["action"] = "unchanged" if artifact.digest == meta[name]["sha256"] else "overwrite"
        previous = artifact.data.decode("utf-8-sig", errors="replace") if artifact.data is not None else None
        meta[name]["diff"] = _preview_diff(name, previous, files[name])
    return meta


def _check(root: Path, ledger: Ledger, kind: str, path: str, text: str | None = None) -> dict[str, object]:
    artifact = read_artifact(root, path, read_content=kind != "file_exists")
    inspection = inspect_file(LocalCheck(kind, path, text), artifact, ledger)
    outcome = inspection.outcome if inspection.outcome in {"passed", "failed"} else "failed"
    return {"kind": kind, "path": path, "outcome": outcome, "evidence": inspection.evidence}


def _run_checks(
    ledger: Ledger, root: Path, plan: dict[str, object], files: dict[str, str],
) -> list[dict[str, object]]:
    task_type = str(plan.get("task_type", "general"))
    artifacts = [str(name) for name in plan.get("artifacts", [])]
    checks = [_check(root, ledger, "file_exists", name) for name in artifacts]
    if task_type == "web" and "index.html" in files:
        checks.append(_check(root, ledger, "html_editorial", "index.html"))
    elif task_type == "data" and "analysis.py" in files:
        checks.append(_check(root, ledger, "contains_text", "analysis.py", "def "))
        if "README.md" in files:
            checks.append(_check(root, ledger, "contains_text", "README.md", "#"))
    elif task_type == "design" and "design-notes.md" in files:
        checks.append(_check(root, ledger, "contains_text", "design-notes.md", "##"))
    elif task_type != "project" and "README.md" in files:
        checks.append(_check(root, ledger, "contains_text", "README.md", "#"))
    for name, content in files.items():
        if name.endswith(".json"):
            checks.append(_check(root, ledger, "json_object", name))
        elif name.endswith(".py"):
            try:
                ast.parse(content, filename=name)
            except SyntaxError as error:
                checks.append({"kind": "python_syntax", "path": name, "outcome": "failed",
                               "evidence": f"{name}: error de sintaxis en la línea {error.lineno}."})
            else:
                checks.append({"kind": "python_syntax", "path": name, "outcome": "passed",
                               "evidence": f"{name}: sintaxis Python válida."})
    return checks


def _receipt(
    run: dict, files: dict[str, str], meta: dict[str, dict[str, object]],
    checks: list[dict[str, object]], notes: list[str],
) -> dict[str, object]:
    passed = sum(1 for check in checks if check["outcome"] == "passed")
    outcome = "passed" if passed == len(checks) else "failed"
    subjects = [{"name": name, "digest": {"sha256": str(meta[name]["sha256"])}} for name in files]
    return build_receipt(
        project=run["project"],
        revision=1,
        task=1,
        requirement="subagent",
        check={"kind": "subagent-v1", "version": SUBAGENT_VERSION},
        subject=subjects,
        result={
            "outcome": outcome,
            "observed": f"{passed}/{len(checks)} comprobaciones locales.",
            "self_evaluated": False,
        },
        procedure={"gate_version": GATE_VERSION},
        evidence={
            "brain": "template" if run["task_type"] != "project" else "host",
            "files": len(files),
            "checks": len(checks),
            "passed": passed,
            "profile_hash": str(run["plan"].get("profile_hash", ""))[:64],
            "targets": len(run["plan"].get("targets", [])),
            "notes": " | ".join(notes)[:300] or "sin notas",
        },
        limitations=[
            "El contenido creativo lo aporta el agente del cliente; las comprobaciones cubren solo los archivos declarados.",
        ],
        replay={"deterministic": True},
    )


def _next_action(run: dict) -> str:
    status = run["status"]
    if status == "needs_targets":
        return "Vuelve a llamar a subagent_prepare con target_files relativos dentro de source_dirs, test_dirs o docs."
    if status in {"waiting_for_host", "preview"}:
        return "Llama a subagent_submit con los archivos; usa confirm=false para previsualizar y confirm=true con el token para escribir."
    if status == "completed":
        return "Revisa el recibo y el resultado. Si quieres revertir los archivos, usa subagent_undo."
    if status == "failed":
        left = MAX_ATTEMPTS - int(run.get("attempts", 0))
        return f"Corrige los archivos indicados y vuelve a enviar. Quedan {max(0, left)} intentos."
    if status == "undone":
        return "Los archivos se revirtieron al estado anterior."
    return "La ejecución está cancelada; prepara otra si la necesitas."


def _public(run: dict) -> dict[str, object]:
    plan = run["plan"]
    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "goal": run["goal"],
        "task_type": run["task_type"],
        "mode": plan.get("mode", "auto"),
        "mode_resolved": plan.get("mode_resolved", "auto"),
        "mode_reason": plan.get("mode_reason", ""),
        "plan": plan,
        "profile": plan.get("project_context"),
        "profile_hash": plan.get("profile_hash"),
        "targets": plan.get("targets", []),
        "limits": {
            "max_files": MAX_FILES,
            "max_file_bytes": MAX_FILE_BYTES,
            "max_total_bytes": MAX_TOTAL_BYTES,
            "max_attempts": MAX_ATTEMPTS,
        },
        "files": run.get("files_meta", {}),
        "checks": run.get("checks", []),
        "receipt": run.get("receipt"),
        "attempts": run.get("attempts", 0),
        "next_action": _next_action(run),
        "external_requests": 0,
    }


def _prompt(plan: BrainPlan, run_id: str, profile: dict) -> str:
    steps = "\n".join(f"{index}. {step}" for index, step in enumerate(plan.steps, 1))
    context = json.dumps(profile_summary(profile), ensure_ascii=False, sort_keys=True)[:2200]
    lines = [
        "Actúa como el agente creativo de Demiurge. No instales nada ni uses claves.",
        f"Objetivo: {plan.goal}",
        "Plan determinista:",
        steps,
        "Contexto del proyecto (solo como referencia; no lo inventes):",
        context,
        "Archivos permitidos: " + (", ".join(plan.artifacts) if plan.artifacts else "(ninguno todavía)"),
        f"Límites: hasta {MAX_FILES} archivos, {MAX_FILE_BYTES} bytes por archivo, {MAX_TOTAL_BYTES} bytes en total.",
        "Puedes usar o mejorar los archivos de partida que devuelve esta herramienta.",
        'Devuelve SOLO un objeto JSON: {"files": {"ruta/relativa": "contenido completo"}, "notes": ["..."]}.',
        "No inventes comprobaciones: Demiurge ejecutará las suyas.",
    ]
    if plan.artifacts:
        lines.append("Escribe exactamente los archivos permitidos; no añadas otros.")
        lines.append(
            f'Después llama a subagent_submit(run_id="{run_id}", files=<files>, confirm=false), '
            "revisa el preview y repite con confirm=true y el confirm_token."
        )
    else:
        lines.append(
            "Vuelve a llamar a subagent_prepare con el mismo objetivo y target_files=[...] "
            "con rutas relativas dentro de source_dirs, test_dirs o docs."
        )
    return "\n".join(lines)


def prepare(
    ledger: Ledger, workspace: Workspace, goal: str, task_type: str = "auto",
    context: dict | None = None, target_files: list[str] | None = None,
    mode: str = "auto",
) -> dict[str, object]:
    """Crea un encargo con contexto de proyecto; no escribe archivos."""
    if mode not in {"auto", "scaffold", "existing"}:
        raise ValueError("Elige mode auto, scaffold o existing.")
    brain = TemplateBrain()
    profile = project_profile.ensure(ledger, workspace)
    resolved, reason, guided_type = _resolve_mode(profile, mode)
    if target_files is not None:
        targets = _validate_targets(workspace, profile, target_files)
        plan = _project_plan(goal, targets)
        starter: dict[str, str] = {}
        notes: list[str] = []
        resolved, reason = "existing", "Objetivos explícitos declarados por el agente."
    elif resolved in {"scaffold", "scaffold_guided"}:
        selected_type = guided_type if task_type == "auto" and guided_type else task_type
        plan = brain.plan(goal, selected_type, context)
        draft = brain.draft(plan)
        starter, notes, targets = draft.files, draft.notes, []
    else:
        plan = _project_plan(goal, [])
        starter, notes, targets = {}, [], []
    plan_data = asdict(plan)
    plan_data.update({
        "project_context": profile_summary(profile),
        "profile_hash": profile["digest"],
        "targets": targets,
        "mode": mode,
        "mode_resolved": resolved,
        "mode_reason": reason,
    })
    run_id = "sub-" + secrets.token_hex(8)
    now = _now()
    run = {
        "run_id": run_id,
        "project": workspace.identity,
        "goal": plan.goal,
        "task_type": plan.task_type,
        "plan": plan_data,
        "status": "waiting_for_host" if plan.artifacts else "needs_targets",
        "draft": starter,
        "submission_digest": "",
        "files_meta": {},
        "checks": [],
        "snapshots": {},
        "receipt": None,
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
    }
    ledger.save_subagent_run(run)
    return {
        **_public(run),
        "starter_files": starter,
        "starter_notes": notes,
        "prompt": _prompt(plan, run_id, profile),
        "profile": profile_summary(profile),
    }


def submit(
    ledger: Ledger, workspace: Workspace, run_id: str, files: dict[str, str] | None = None,
    notes: list[str] | None = None, confirm: bool = False, confirm_token: str = "",
    *, key: bytes,
) -> dict[str, object]:
    """Previsualiza o escribe el borrador, ejecuta checks y emite un recibo."""
    run = ledger.load_subagent_run(run_id)
    if run is None or run["project"] != workspace.identity:
        raise ValueError("No encuentro esa ejecución en este proyecto.")
    if run["status"] == "cancelled":
        raise ValueError("La ejecución está cancelada; prepara otra.")
    if run["status"] == "undone":
        raise ValueError("La ejecución ya se revirtió; prepara otra.")
    if run["status"] == "completed":
        candidate = files if files is not None else run.get("draft") or {}
        if _digest(candidate) == run["submission_digest"]:
            return _public(run)
        raise ValueError("La ejecución ya terminó; prepara otra para un cambio nuevo.")
    if int(run.get("attempts", 0)) >= MAX_ATTEMPTS:
        raise ValueError("Se agotaron los intentos de esta ejecución.")
    if not run["plan"].get("artifacts"):
        raise ValueError("Este encargo necesita target_files; vuelve a llamar a subagent_prepare con rutas relativas.")
    candidate = files if files is not None else run.get("draft")
    normalized, meta = _validate_files(candidate, [str(name) for name in run["plan"]["artifacts"]])
    digest = _digest(normalized)
    profile_hash = str(run["plan"].get("profile_hash", ""))
    clean_notes = _validate_notes(notes)
    if run["status"] == "failed" and digest == run.get("submission_digest"):
        raise ValueError("Ese contenido ya falló; corrige los archivos antes de reintentar.")
    if confirm and run["status"] != "preview":
        raise ValueError("Primero previsualiza con confirm=false.")
    if not confirm:
        meta = _preview_meta(workspace.root, normalized, meta)
        run.update(status="preview", draft=normalized, submission_digest=digest,
                   files_meta=meta, updated_at=_now())
        ledger.save_subagent_run(run)
        return {
            **_public(run),
            "preview": True,
            "confirm_token": _token(key, run_id, digest, profile_hash),
            "next_action": "Revisa el preview. Si es correcto, repite con confirm=true y el confirm_token.",
        }
    if run["task_type"] == "project":
        fresh = project_profile.ensure(ledger, workspace, refresh=True)
        if fresh["digest"] != profile_hash:
            raise ValueError("El proyecto cambió desde que preparaste el encargo; vuelve a prepararlo.")
    if not secrets.compare_digest(confirm_token, _token(key, run_id, digest, profile_hash)):
        raise ValueError("El token de confirmación no coincide con los archivos enviados.")

    meta = _preview_meta(workspace.root, normalized, meta)
    snapshots = _write_files(workspace.root, run_id, normalized, run["plan"].get("targets", []))
    checks = _run_checks(ledger, workspace.root, run["plan"], normalized)
    passed = all(check["outcome"] == "passed" for check in checks)
    receipt = _receipt(run, normalized, meta, checks, clean_notes)
    run.update(
        status="completed" if passed else "failed",
        draft={},
        submission_digest=digest,
        files_meta=meta,
        checks=checks,
        snapshots=snapshots,
        receipt=receipt,
        attempts=int(run.get("attempts", 0)) + 1,
        updated_at=_now(),
    )
    ledger.save_subagent_run(run)
    return _public(run)


def status(ledger: Ledger, workspace: Workspace, run_id: str) -> dict[str, object]:
    run = ledger.load_subagent_run(run_id)
    if run is None or run["project"] != workspace.identity:
        raise ValueError("No encuentro esa ejecución en este proyecto.")
    return _public(run)


def cancel(ledger: Ledger, workspace: Workspace, run_id: str) -> dict[str, object]:
    run = ledger.load_subagent_run(run_id)
    if run is None or run["project"] != workspace.identity:
        raise ValueError("No encuentro esa ejecución en este proyecto.")
    if run["status"] in {"completed", "failed", "undone"}:
        return _public(run)
    if run["status"] != "cancelled":
        run.update(status="cancelled", draft={}, updated_at=_now())
        ledger.save_subagent_run(run)
    return _public(run)


def undo(ledger: Ledger, workspace: Workspace, run_id: str) -> dict[str, object]:
    """Restaura los archivos que Demiurge sobrescribió y elimina los que creó."""
    run = ledger.load_subagent_run(run_id)
    if run is None or run["project"] != workspace.identity:
        raise ValueError("No encuentro esa ejecución en este proyecto.")
    if not run.get("snapshots"):
        raise ValueError("Esta ejecución no tiene una instantánea que revertir.")
    restored: list[str] = []
    deleted: list[str] = []
    missing: list[str] = []
    conflicts: list[str] = []
    for name, state in run["snapshots"].items():
        relative = relative_check_path(name)
        target = workspace.root / relative
        expected = state.get("sha256")
        if state.get("existed"):
            if not state.get("saved"):
                missing.append(name)
                continue
            if not target.exists() or target.is_symlink() or not target.is_file():
                conflicts.append(name)
                continue
            if expected and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                conflicts.append(name)
                continue
            snapshot = _snapshot_root(workspace.root, run_id) / relative
            if not snapshot.is_file():
                missing.append(name)
                continue
            parent = _safe_dir(workspace.root, relative.parts[:-1])
            descriptor, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=parent)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(snapshot.read_bytes())
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            restored.append(name)
        elif target.exists():
            if target.is_symlink() or not target.is_file():
                missing.append(name)
                continue
            if expected and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                conflicts.append(name)
                continue
            target.unlink()
            deleted.append(name)
    run.update(status="undone", updated_at=_now())
    ledger.save_subagent_run(run)
    return {
        "run_id": run_id,
        "status": "undone",
        "restored": restored,
        "deleted": deleted,
        "not_restored": missing + conflicts,
        "conflicts": conflicts,
        "external_requests": 0,
    }


__all__ = [
    "MAX_ATTEMPTS", "MAX_FILES", "MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "SUBAGENT_VERSION",
    "cancel", "prepare", "status", "submit", "undo",
]
