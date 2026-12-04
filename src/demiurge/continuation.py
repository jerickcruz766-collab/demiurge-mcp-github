"""Import user-selected context from Demiurge Portátil and FreeTier Pilot."""

import json
from dataclasses import asdict
from importlib.resources import files

from .development import Checkpoint, SECRET, work_checkpoint
from .ledger import Ledger
from .workflow import project_workflow

CAPSULE_DIGEST_LIMIT = 5 * 1024 * 1024
PORTABLE_SCHEMA = "demiurge-continuation/1"
RESUME_SCHEMA = "demiurge-resume/1"


def text_field(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"Falta texto válido en {field}.")
    if SECRET.search(value):
        raise ValueError("Retira la posible credencial antes de importar la cápsula.")
    text = " ".join(value.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def review_capsule(body: str) -> tuple[str, Checkpoint]:
    if not body or len(body) > CAPSULE_DIGEST_LIMIT or len(body.encode("utf-8")) > CAPSULE_DIGEST_LIMIT:
        raise ValueError("Usa un archivo JSON de hasta 5 MiB.")
    try:
        capsule = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("La cápsula debe ser un archivo JSON válido.") from None
    if not isinstance(capsule, dict):
        raise ValueError("La cápsula debe contener un objeto JSON.")
    if capsule.get("schema") == RESUME_SCHEMA:
        criterion = text_field(capsule.get("criterion"), 155, "el criterio")
        return "demiurge-plan", Checkpoint(
            text_field(capsule.get("goal"), 240, "el objetivo"),
            [f"Criterio por comprobar: {criterion}"], [],
            text_field(capsule.get("next_step"), 240, "el siguiente paso"),
        )
    if capsule.get("schema") == PORTABLE_SCHEMA:
        if set(capsule) != {"schema", "goal", "criterion", "proposals", "next_step"}:
            raise ValueError("Usa la cápsula que genera Demiurge Portátil.")
        proposals = capsule["proposals"]
        if not isinstance(proposals, list) or len(proposals) > 2:
            raise ValueError("La cápsula puede incluir hasta dos propuestas.")
        criterion = text_field(capsule["criterion"], 155, "el criterio")
        decisions = [f"Criterio por comprobar: {criterion}"]
        decisions.extend("Propuesta: " + text_field(item, 160, "una propuesta") for item in proposals)
        return "demiurge-portatil", Checkpoint(text_field(capsule["goal"], 240, "el objetivo"), decisions, [],
                                              text_field(capsule["next_step"], 240, "el siguiente paso"))
    if (type(capsule.get("schema_version")) is int and capsule["schema_version"] == 1
            and type(capsule.get("recipe_version")) is int and capsule["recipe_version"] == 1
            and capsule.get("locale") == "es" and isinstance(capsule.get("task"), dict)
            and isinstance(capsule.get("evidence"), list)):
        task = capsule["task"]
        goal = text_field(task.get("goal"), 240, "el objetivo")
        criterion = text_field(task.get("criterion") or "Acordar el primer criterio observable.", 155, "el criterio")
        return "freetier-pilot", Checkpoint(goal, [f"Criterio por comprobar: {criterion}"], [],
                                           "Verifica el criterio en este proyecto antes de registrar el resultado.")
    raise ValueError("Usa una cápsula de Demiurge Portátil o una cápsula JSON de FreeTier Pilot v1.")


def export_plan(ledger: Ledger, name: str) -> dict:
    report = project_workflow(ledger, name, operation="status", details=True)
    if report["status"] == "missing":
        raise ValueError("Elige un plan guardado que puedas retomar.")
    snapshot = report["workflow"]
    specification = snapshot["specification"]
    task = report.get("next_task", {})
    observations = [
        {"task": int(task_id), "outcome": result["outcome"], "artifact_sha256": result["artifact_sha256"]}
        for task_id, result in snapshot["results"].items() if "artifact_sha256" in result
    ]
    return {"schema": RESUME_SCHEMA, "name": report["name"], "revision": report["revision"],
            "goal": specification["goal"], "constraints": specification["constraints"],
            "criterion": report.get("checks", [specification["requirements"][0]["check"]])[0],
            "next_step": task.get("title") or report.get("next_step", "Revisa el estado actual del plan."),
            "observations": observations}


def continue_capsule(ledger: Ledger | None, body: str, name: str | None = None) -> dict:
    source, checkpoint = review_capsule(body)
    if name is None:
        result = {"status": "preview"}
    else:
        if ledger is None:
            raise ValueError("Vincula el punto de control a una carpeta de proyecto.")
        result = work_checkpoint(ledger, name, checkpoint, create_only=True)
    return {**result, "source": source, "checkpoint": asdict(checkpoint), "external_requests": 0}


def portable_page(*, standalone: bool = True) -> str:
    resources = files("demiurge").joinpath("web")
    page = resources.joinpath("portable.html").read_text(encoding="utf-8")
    if not standalone:
        return (page.replace("'unsafe-inline'", "'self'")
                .replace("<!-- portable-style -->", '<link rel="stylesheet" href="/portable.css">')
                .replace("<!-- portable-script -->", '<script src="/portable.js"></script>'))
    style = resources.joinpath("portable.css").read_text(encoding="utf-8")
    script = resources.joinpath("portable.js").read_text(encoding="utf-8")
    return page.replace("<!-- portable-style -->", f"<style>\n{style}</style>").replace(
        "<!-- portable-script -->", f"<script>\n{script}</script>")
