"""Deterministic local brains for the offline subagent.

The default brain does not call a model and does not use the network. It turns a
goal into a small plan and a safe scaffold. A local model (Ollama or a local
FreeLLMAPI gateway) can implement the same protocol later without changing the
verification path.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Literal, Protocol

from .development import SECRET

TaskType = Literal["web", "data", "design", "general"]
TASK_TYPES = ("web", "data", "design", "general")


@dataclass(frozen=True)
class BrainPlan:
    goal: str
    task_type: str
    steps: list[str]
    acceptance: list[str]
    artifacts: list[str]
    limits: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BrainDraft:
    files: dict[str, str]
    notes: list[str] = field(default_factory=list)


class Brain(Protocol):
    name: str

    def available(self) -> bool: ...

    def plan(self, goal: str, task_type: str = "web", context: dict | None = None) -> BrainPlan: ...

    def draft(self, plan: BrainPlan) -> BrainDraft: ...


def _goal(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("El objetivo debe ser texto.")
    value = " ".join(value.split())
    if not 1 <= len(value) <= 400:
        raise ValueError("El objetivo debe tener entre 1 y 400 caracteres.")
    if SECRET.search(value):
        raise ValueError("Quita la credencial del objetivo.")
    return value


def _task_type(value: str) -> str:
    if value == "auto":
        return "web"
    if value not in TASK_TYPES:
        raise ValueError("Elige web, data, design o general.")
    return value


class TemplateBrain:
    """Offline, deterministic brain. It never calls a model or the network."""

    name = "template"

    def available(self) -> bool:
        return True

    def plan(self, goal: str, task_type: str = "web", context: dict | None = None) -> BrainPlan:
        goal = _goal(goal)
        kind = _task_type(task_type)
        if kind == "web":
            steps = [
                "Acordar la acción principal y el criterio observable.",
                "Crear una página con estructura, estilos y una interacción mínima.",
                "Comprobar que la página carga y que la interacción cambia el estado.",
            ]
            acceptance = ["El archivo HTML existe y se abre.", "La interacción cambia el estado visible."]
            artifacts = ["index.html", "style.css", "app.js"]
        elif kind == "data":
            steps = [
                "Definir la entrada y la salida esperada.",
                "Crear un script que lea la entrada y resuma los datos.",
                "Comprobar el resultado con un caso pequeño y un caso vacío.",
            ]
            acceptance = ["El script se ejecuta sin red.", "El resumen coincide con el caso de prueba."]
            artifacts = ["analysis.py", "README.md"]
        elif kind == "design":
            steps = [
                "Definir la jerarquía y el criterio visual.",
                "Crear una nota de diseño con estados y comprobaciones.",
                "Revisar contraste, foco y movimiento reducido.",
            ]
            acceptance = ["La nota enumera jerarquía, estados y límites.", "La revisión cubre foco y contraste."]
            artifacts = ["design-notes.md"]
        else:
            steps = [
                "Aclarar el resultado y cómo se comprobará.",
                "Preparar un borrador mínimo y una comprobación.",
                "Registrar el resultado y el siguiente paso.",
            ]
            acceptance = ["El resultado se puede comprobar sin red.", "El siguiente paso es explícito."]
            artifacts = ["README.md"]
        limits = [
            "Plantilla determinista: no genera texto libre ni código complejo.",
            "No sustituye a un modelo local para variantes o explicaciones largas.",
        ]
        return BrainPlan(goal, kind, steps, acceptance, artifacts, limits)

    def draft(self, plan: BrainPlan) -> BrainDraft:
        if not isinstance(plan, BrainPlan):
            raise ValueError("El plan debe venir de TemplateBrain.plan.")
        if plan.task_type == "web":
            title = html.escape(plan.goal)
            return BrainDraft(
                {
                    "index.html": _html(title),
                    "style.css": _css(),
                    "app.js": _js(),
                },
                ["Abre index.html y pulsa el botón para comprobar el cambio de estado."],
            )
        if plan.task_type == "data":
            return BrainDraft({"analysis.py": _analysis(), "README.md": _readme(plan)}, ["Ejecuta con un CSV pequeño."])
        if plan.task_type == "design":
            return BrainDraft({"design-notes.md": _design(plan)}, ["Revisa contraste, foco y movimiento reducido."])
        return BrainDraft({"README.md": _readme(plan)}, ["Convierte el plan en tareas verificables."])


def _html(title: str) -> str:
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <main>
    <p class="eyebrow">Borrador local</p>
    <h1>{title}</h1>
    <p>Este archivo lo generó una plantilla determinista. Edítalo y comprueba el resultado.</p>
    <button id="action" type="button">Empezar</button>
    <p id="status" role="status" aria-live="polite">Pendiente.</p>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""


def _css() -> str:
    return """/* Borrador local: sin fuentes ni recursos externos. */
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, sans-serif; line-height: 1.6; }
main { max-width: 42rem; margin: 4rem auto; padding: 1.5rem; }
h1 { line-height: 1.15; }
.eyebrow { text-transform: uppercase; letter-spacing: .08em; font-size: .8rem; }
button { font: inherit; padding: .6rem 1rem; border-radius: .5rem; border: 1px solid currentColor; cursor: pointer; }
button:focus-visible { outline: 3px solid Highlight; outline-offset: 3px; }
@media (prefers-reduced-motion: reduce) { * { scroll-behavior: auto; } }
"""


def _js() -> str:
    return """const button = document.getElementById("action");
const status = document.getElementById("status");
if (button && status) {
  button.addEventListener("click", () => {
    document.body.dataset.ready = "true";
    status.textContent = "Listo. La interacción cambió el estado.";
  });
}
"""


def _analysis() -> str:
    return '''"""Lee un CSV y muestra un resumen. Sin red ni dependencias."""
import argparse
import csv
from pathlib import Path


def summary(path: Path) -> dict[str, int]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return {"rows": len(rows), "columns": len(rows[0]) if rows else 0}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(summary(args.path))


if __name__ == "__main__":
    main()
'''


def _readme(plan: BrainPlan) -> str:
    steps = "\n".join(f"{index}. {step}" for index, step in enumerate(plan.steps, 1))
    checks = "\n".join(f"- {item}" for item in plan.acceptance)
    return f"# {plan.goal}\n\n## Pasos\n{steps}\n\n## Comprobaciones\n{checks}\n"


def _design(plan: BrainPlan) -> str:
    return f"""# Diseño: {plan.goal}

## Jerarquía
1. Título y propósito.
2. Acción principal.
3. Estado y siguiente paso.

## Comprobaciones
{chr(10).join(f"- {item}" for item in plan.acceptance)}

## Límites
- Revisar contraste, foco visible y movimiento reducido.
- No se incluyen imágenes ni recursos externos.
"""


__all__ = ["Brain", "BrainDraft", "BrainPlan", "TASK_TYPES", "TemplateBrain", "TaskType"]
