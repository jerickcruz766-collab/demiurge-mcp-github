"""Local guidance for preparing, checking and resuming small tasks."""

import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Literal

from .ledger import Ledger

TaskType = Literal["auto", "web", "web_data", "web_test", "design", "automation", "general"]
Audience = Literal["unknown", "local", "shared"]


@dataclass(frozen=True)
class FailedAttempt:
    operation: str
    symptom: str
    new_evidence: bool = False


@dataclass(frozen=True)
class Checkpoint:
    goal: str
    decisions: list[str]
    verified: list[str]
    next_step: str


@dataclass(frozen=True)
class Guide:
    approach: str
    first_step: str
    verify: tuple[str, ...]
    references: tuple[str, ...]


PLAYWRIGHT = "https://playwright.dev/docs/writing-tests"
SPEC_KIT = "https://github.com/github/spec-kit"
WEB_TEST_REFERENCE = (
    "https://github.com/anthropics/skills/tree/"
    "e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/webapp-testing"
)
GUIDES = {
    "web": Guide(
        "Empieza con una página HTML y CSS. Vite es opcional si el proyecto necesita módulos o un paso de compilación.",
        "Construye una sola pantalla con la acción principal indicada por el usuario.",
        ("Prueba la acción en móvil y escritorio.",
         "Comprueba navegación por teclado y estados vacío, de error y de éxito donde apliquen."),
        ("https://vite.dev/guide/", PLAYWRIGHT),
    ),
    "web_data": Guide(
        "Para uso personal, Flask con plantillas y SQLite permite un prototipo en un solo proceso.",
        "Construye un formulario y una lista para crear y volver a leer un tipo de registro.",
        ("Crea un registro, reinicia la aplicación y comprueba que sigue visible.",
         "Rechaza entradas inválidas y usa consultas parametrizadas."),
        ("https://flask.palletsprojects.com/en/stable/tutorial/database/", "https://www.sqlite.org/whentouse.html"),
    ),
    "web_data_shared": Guide(
        "Para cuentas separadas, considera Django con su autenticación integrada. Usa PostgreSQL si el "
        "despliegue requiere una base compartida o escrituras concurrentes.",
        "Construye un flujo de inicio de sesión y un tipo de registro con permisos en el servidor.",
        ("Prueba que una segunda cuenta no puede leer ni editar un registro ajeno.",
         "Comprueba que los datos sobreviven a un reinicio y que las migraciones se aplican en una base vacía."),
        ("https://docs.djangoproject.com/en/stable/topics/auth/default/",
         "https://docs.djangoproject.com/en/stable/intro/tutorial02/"),
    ),
    "web_test": Guide(
        "Comprueba una acción de la web local con datos de ejemplo y con el navegador o las pruebas que ya usa el proyecto.",
        "Abre el HTML si es estático o inicia la web con el comando documentado del proyecto. "
        "Escribe qué acción harás y qué resultado esperas ver.",
        ("Espera a que aparezca el control. Identifícalo por su texto, etiqueta o función en la interfaz visible.",
         "Haz la acción y comprueba el texto, estado o cambio de pantalla que esperabas.",
         "Si falla, registra el primer error relevante de la consola o toma una captura de la zona afectada "
         "con datos ficticios."),
        (PLAYWRIGHT, WEB_TEST_REFERENCE),
    ),
    "design": Guide(
        "Empieza por la acción principal, los estilos existentes y una jerarquía legible. Open Props ofrece "
        "variables CSS si necesitas una base de diseño.",
        "Diseña una pantalla completa con datos de ejemplo y estados de interacción.",
        ("Comprueba el contraste, el foco y los controles con teclado.",
         "Prueba que la acción principal y los estados siguen claros en móvil y escritorio."),
        ("https://github.com/argyleink/open-props", "https://www.w3.org/WAI/WCAG22/quickref/"),
    ),
    "automation": Guide(
        "Empieza con un comando local y argumentos explícitos. argparse basta para una interfaz Python sencilla.",
        "Prueba la transformación con una entrada ficticia y una vista previa de los cambios.",
        ("Comprueba una entrada válida, una vacía y una inválida.",
         "Repite la operación sobre la misma entrada y comprueba que el resultado es el esperado."),
        ("https://docs.python.org/3/library/argparse.html",),
    ),
    "general": Guide(
        "Escribe el resultado en una frase y elige la ruta más corta que se pueda comprobar.",
        "Completa una parte pequeña de extremo a extremo con una entrada de ejemplo.",
        ("Define un resultado observable antes de cambiar archivos.",
         "Comprueba el ejemplo y conserva la evidencia para el siguiente paso."),
        (SPEC_KIT,),
    ),
}

WEB = re.compile(r"\b(web|pagina|sitio|website|dashboard)\b")
WEB_TEST_INTENT = re.compile(
    r"^(?:(?:quiero|necesito)\s+)?"
    r"(?:prueba|probar|verifica|verificar|comprueba|comprobar|test|testea|testear|verify|check)\b"
)
WEB_TEST_SUBJECT = re.compile(r"\b(frontend|navegador|browser|formulario)\b")
DATA = re.compile(r"\b(base de datos|database|sqlite|postgresql|guardar registros|guardar datos)\b")
DESIGN = re.compile(r"\b(disena|disenar|diseno|redisenar|rediseno|interfaz|mockup|wireframe|design)\b")
AUTOMATION = re.compile(r"\b(automatiza|automatizar|automatizacion|script|cli|automation)\b")
SHARED_USE = re.compile(r"\b(varias personas|varios usuarios|cada usuario|cuentas separadas|multiusuario)\b")
PERSONAL_USE = re.compile(r"\b(solo yo|solo para mi|uso personal|en mi computadora)\b")
CHECKPOINT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
SECRET = re.compile(
    r"\b(?:nvapi-|gsk_|sk-or-v1-|sk-ant-|sk-|ghp_|github_pat_|AIza)[A-Za-z0-9_-]{12,}"
    r"|\b(?:authorization\s*:\s*bearer\s+|(?:api[_ -]?key|tokenlab_api_key)\s*[:=]\s*[\"']?)[^\s\"']{12,}",
    re.IGNORECASE,
)


def normalized(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).split())


def bounded_text(value: str, limit: int, field: str) -> str:
    value = value.strip()
    if not 1 <= len(value) <= limit:
        raise ValueError(f"{field} debe tener entre 1 y {limit} caracteres.")
    return value


def detect_task(goal: str) -> str:
    if WEB_TEST_INTENT.search(goal) and (WEB.search(goal) or WEB_TEST_SUBJECT.search(goal)):
        return "web_test"
    if WEB.search(goal) and DATA.search(goal):
        return "web_data"
    if DESIGN.search(goal):
        return "design"
    if WEB.search(goal):
        return "web"
    if AUTOMATION.search(goal):
        return "automation"
    return "general"


def diagnose(attempts: list[FailedAttempt]) -> dict[str, object]:
    if len(attempts) > 4:
        raise ValueError("Resume hasta cuatro intentos fallidos recientes.")
    signatures = [
        (normalized(bounded_text(attempt.operation, 180, "La operación")),
         normalized(bounded_text(attempt.symptom, 500, "El síntoma")))
        for attempt in attempts
    ]
    repeated = len(signatures) >= 2 and signatures[-1] == signatures[-2] and not any(
        attempt.new_evidence for attempt in attempts[-2:]
    )
    return {
        "mode": "diagnostic",
        "repeated_failure": repeated,
        "next_step": (
            "Pausa esa repetición. Reproduce el fallo en el caso más pequeño posible y cambia una sola hipótesis."
            if repeated else
            "Aísla el primer fallo con una comprobación pequeña y anota qué evidencia nueva aporta."
        ),
        "verify": "Comprueba primero el caso mínimo y luego el flujo original. Registra el resultado observado.",
        "second_opinion": (
            "Si la prueba sigue sin aclarar la causa, usa consult_oracle con un proveedor habilitado. "
            "Comparte solo el síntoma, la hipótesis y el resultado de la prueba."
        ),
        "external_requests": 0,
    }


def plan_task(goal: str, scope: TaskType = "auto", audience: Audience = "unknown",
              existing_project: bool = False, attempts: list[FailedAttempt] | None = None) -> dict[str, object]:
    text = normalized(bounded_text(goal, 1600, "La tarea"))
    if attempts:
        return diagnose(attempts)
    task = detect_task(text) if scope == "auto" else scope
    if task == "web_data" and audience == "unknown":
        if SHARED_USE.search(text):
            audience = "shared"
        elif PERSONAL_USE.search(text):
            audience = "local"
    guide_id = "web_data_shared" if task == "web_data" and audience == "shared" else task
    guide = GUIDES[guide_id]
    use_project_guidance = existing_project and task != "web_test"
    approach = (
        "Mantén la arquitectura y dependencias del proyecto. Aplica la guía a la parte que el usuario pidió."
        if use_project_guidance else guide.approach
    )
    result: dict[str, object] = {
        "mode": "plan",
        "guide": guide_id,
        "approach": approach,
        "first_step": guide.first_step,
        "verify": guide.verify,
        "references": (SPEC_KIT,) if use_project_guidance else guide.references,
        "external_requests": 0,
    }
    if task == "web_data" and audience == "unknown":
        result["question"] = "¿La usarás solo tú en esta computadora o habrá varias personas con sus propios datos?"
    return result


def work_name(name: str) -> str:
    name = name.strip().lower()
    if SECRET.search(name):
        raise ValueError("Usa un nombre de tarea sin credenciales.")
    if not CHECKPOINT_NAME.fullmatch(name):
        raise ValueError("Usa un nombre de 2 a 64 caracteres con letras a-z, números o guiones.")
    return name


def work_checkpoint(ledger: Ledger, name: str, snapshot: Checkpoint | None = None,
                    *, create_only: bool = False) -> dict[str, object]:
    name = work_name(name)
    if snapshot is None:
        saved = ledger.load_checkpoint(name)
        return {"name": name, "status": "found" if saved is not None else "missing", "checkpoint": saved}

    if len(snapshot.decisions) > 3 or len(snapshot.verified) > 3:
        raise ValueError("Guarda hasta tres decisiones y tres resultados comprobados.")
    data = asdict(Checkpoint(
        goal=bounded_text(snapshot.goal, 240, "El objetivo"),
        decisions=[bounded_text(item, 180, "Cada decisión") for item in snapshot.decisions],
        verified=[bounded_text(item, 180, "Cada resultado comprobado") for item in snapshot.verified],
        next_step=bounded_text(snapshot.next_step, 240, "El siguiente paso"),
    ))
    if SECRET.search(str(data)):
        raise ValueError("Quita la credencial del resumen antes de guardar el punto de control.")
    ledger.save_checkpoint(name, data, create_only=create_only)
    return {"name": name, "status": "saved"}
