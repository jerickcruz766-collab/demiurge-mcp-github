"""Run a paired local experiment through the installed MCP and isolated storage."""

import asyncio
import sys
import tempfile
from contextlib import asynccontextmanager
from html.parser import HTMLParser

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


PROJECT = "formularios-demo"
CONTEXT = "envio-formulario"
VALID_MARKUP = {
    "email": '<label>Correo <input name="email" type="email" required></label>',
    "submit": '<button type="submit">Enviar</button>',
    "confirmation": '<output aria-live="polite">Enviado</output>',
}


class FormChecks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = set()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "input" and attrs.get("name") == "email" and attrs.get("type") == "email" and "required" in attrs:
            self.found.add("email")
        if tag == "button" and attrs.get("type") == "submit":
            self.found.add("submit")
        if tag == "output" and attrs.get("aria-live") == "polite":
            self.found.add("confirmation")


def run_fixture(defects: tuple[str, ...], checklist: bool) -> int:
    fields = {name: markup for name, markup in VALID_MARKUP.items() if name not in defects}
    for attempt in range(1, len(VALID_MARKUP) + 2):
        check = FormChecks()
        check.feed("<form>" + "".join(fields.values()) + "</form>")
        problems = [name for name in VALID_MARKUP if name not in check.found]
        if not problems:
            return attempt
        for name in problems if checklist else problems[:1]:
            fields[name] = VALID_MARKUP[name]
    raise AssertionError("El formulario no superó la comprobación.")


@asynccontextmanager
async def connect(directory: str):
    server = StdioServerParameters(command=sys.executable, args=["-m", "demiurge", "mcp"],
                                   env={"DEMIURGE_HOME": directory})
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            yield session


async def call(session, tool: str, **arguments) -> dict:
    result = await session.call_tool(tool, arguments)
    if result.isError:
        raise RuntimeError(result.content)
    return result.structuredContent


async def prepare(session, name: str, project: str = PROJECT) -> dict:
    async def workflow(operation: str, **fields) -> dict:
        return await call(session, "development_workflow", name=name, operation=operation, **fields)

    spec = await workflow("specify", specification={
        "goal": "Revisar un formulario local de demostración", "learning_project": project,
        "requirements": [{"behavior": "Correo, envío y confirmación", "check": "Inspección de tres controles HTML"}],
    })
    return await workflow("plan", revision=spec["revision"], plan={
        "approach": "Comparar dos formas de corregir un formulario en una copia de prueba",
        "tasks": [{"title": "Comprobar elementos del formulario", "requirements": [1], "learning_context": CONTEXT}],
    })


async def main() -> None:
    train = {"contacto": ("email", "submit"), "reservas": ("submit", "confirmation"),
             "boletin": ("email", "confirmation")}
    test = {"inscripciones": ("email", "submit", "confirmation"),
            "solicitudes": ("email", "confirmation"), "invitaciones": ("email",)}
    with tempfile.TemporaryDirectory() as directory:
        async with connect(directory) as session:
            for name, defects in train.items():
                planned = await prepare(session, name)
                assert planned["learning"]["status"] == "baseline"
                baseline = run_fixture(defects, checklist=False)
                candidate = run_fixture(defects, checklist=True)
                await call(session, "development_workflow", name=name, operation="verify", revision=planned["revision"],
                           result={"task": 1, "outcome": "passed", "evidence": "Los tres controles fueron comprobados.",
                                   "comparison": {"strategy": "checklist", "attempts": candidate,
                                                  "baseline_outcome": "passed", "baseline_attempts": baseline}})

        baseline_cycles = learned_cycles = 0
        async with connect(directory) as session:
            for name, defects in test.items():
                planned = await prepare(session, name)
                use_checklist = planned["learning"].get("strategy") == "checklist"
                assert use_checklist and planned["external_requests"] == 0
                baseline_cycles += run_fixture(defects, checklist=False)
                learned_cycles += run_fixture(defects, checklist=use_checklist)
            separate = await prepare(session, "panel-de-comunidad", project="comunidad-demo")
            assert separate["learning"]["status"] == "baseline"
            usage = await call(session, "usage_status")
            assert not usage["today"] and not usage["enabled_for_mcp"]

    print(f"Tres formularios nuevos aprobados con ambos métodos. Ciclos base: {baseline_cycles}. "
          f"Ciclos con aprendizaje: {learned_cycles}.")
    print("La estrategia sobrevivió al reinicio de MCP, se limitó al proyecto y no usó proveedores externos.")


if __name__ == "__main__":
    asyncio.run(main())
