"""Compare paired Claude Code and Codex runs using explicitly chosen local files."""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

USAGE_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
MAX_FILE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Measurement:
    usage: tuple[int, int, int, int]
    usd: Decimal | None


@dataclass(frozen=True)
class Arm:
    passed: bool
    calls: tuple[Measurement, ...]


@dataclass(frozen=True)
class Pair:
    label: str
    baseline: Arm
    optimized: Arm


def read_input(path: Path) -> bytes:
    with path.open("rb") as handle:
        payload = handle.read(MAX_FILE_BYTES + 1)
    if len(payload) > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} supera el límite de 4 MiB.")
    return payload


def read_json(path: Path) -> dict:
    obj = json.loads(read_input(path), parse_float=Decimal)
    if not isinstance(obj, dict):
        raise ValueError(f"{path.name} debe contener un objeto JSON.")
    return obj


def measure_claude(path: Path) -> tuple[str, Measurement, bool]:
    result = read_json(path)
    session = result.get("session_id")
    if result.get("type") != "result" or not isinstance(session, str) or not session.strip():
        raise ValueError(f"{path.name} necesita un resultado de Claude Code con session_id.")
    usage = result.get("usage")
    if not isinstance(usage, dict) or any(
        type(usage.get(field)) is not int or usage[field] < 0 for field in USAGE_FIELDS
    ):
        raise ValueError(f"{path.name} necesita los cuatro contadores de tokens.")
    cost = result.get("total_cost_usd")
    if cost is not None:
        if type(cost) not in (int, Decimal) or not Decimal(cost).is_finite() or cost < 0:
            raise ValueError(f"{path.name} tiene un coste inválido.")
        cost = Decimal(cost)
    error = result.get("is_error")
    if type(error) is not bool:
        raise ValueError(f"{path.name} necesita is_error verdadero o falso.")
    counts = tuple(usage[field] for field in USAGE_FIELDS)
    return session, Measurement(counts, cost), error


def measure_codex(path: Path) -> tuple[str, Measurement, bool]:
    raw = read_input(path)
    codec = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    events = [json.loads(line) for line in raw.decode(codec).splitlines() if line.strip()]
    if any(not isinstance(event, dict) for event in events):
        raise ValueError(f"{path.name} necesita eventos JSONL de Codex.")
    sessions = [event.get("thread_id") for event in events if event.get("type") == "thread.started"]
    terminals = [event for event in events if event.get("type") in {"turn.completed", "turn.failed"}]
    if len(sessions) != 1 or not isinstance(sessions[0], str) or not sessions[0].strip() or len(terminals) != 1:
        raise ValueError(f"{path.name} necesita una ejecución de Codex con un hilo y un turno terminal.")
    terminal = terminals[0]
    usage = terminal.get("usage")
    fields = ("input_tokens", "cached_input_tokens", "output_tokens")
    if not isinstance(usage, dict) or any(type(usage.get(key)) is not int or usage[key] < 0 for key in fields):
        raise ValueError(f"{path.name} carece de contadores de Codex. Declara el turno sin medición.")
    total, cached, output = (usage[key] for key in fields)
    if cached > total:
        raise ValueError(f"{path.name} registra más tokens en caché que de entrada.")
    return sessions[0], Measurement((total - cached, 0, cached, output), None), terminal["type"] == "turn.failed"


def measure(path: Path, seen: set[str], agent: str) -> tuple[Measurement, bool]:
    session, result, error = (measure_codex(path) if agent == "codex" else measure_claude(path))
    reference = f"{agent}:{session}"
    if reference in seen:
        raise ValueError(f"{path.name} repite una sesión ya contabilizada.")
    seen.add(reference)
    return result, error


def read_arm(folder: Path, obj: object, seen: set[str], agent: str) -> Arm:
    if not isinstance(obj, dict) or type(obj.get("tests_passed")) is not bool:
        raise ValueError("Cada ejecución debe indicar tests_passed según su verificación independiente.")
    main = obj.get("result")
    auxiliary = obj.get("auxiliary")
    if not isinstance(auxiliary, list) or not all(
        isinstance(path, str) and path.strip() for path in [main, *auxiliary]
    ):
        raise ValueError("Indica result y la lista auxiliary, vacía si no hubo llamadas auxiliares.")
    primary, error = measure(folder / main, seen, agent)
    if error and obj["tests_passed"]:
        raise ValueError("Una ejecución fallida no puede registrarse como tarea resuelta.")
    calls = (primary, *(measure(folder / path, seen, agent)[0] for path in auxiliary))
    return Arm(obj["tests_passed"], calls)


def compare_manifest(path: Path) -> str:
    obj = read_json(path)
    model = obj.get("model")
    agent = obj.get("agent", "claude-code")
    rows = obj.get("pairs")
    if type(obj.get("version")) is not int or obj["version"] != 1:
        raise ValueError("El manifiesto necesita version 1.")
    if not isinstance(model, str) or not model.strip() or not isinstance(rows, list) or not rows:
        raise ValueError("El manifiesto necesita model y al menos un par en pairs.")
    if agent not in ("claude-code", "codex"):
        raise ValueError("El agente debe ser claude-code o codex.")
    ids: set[str] = set()
    seen: set[str] = set()
    pairs = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("Cada par necesita un id de tarea y repetición.")
        if row["id"] in ids:
            raise ValueError("Los id de los pares deben ser únicos.")
        ids.add(row["id"])
        pairs.append(Pair(
            row["id"], read_arm(path.parent, row.get("baseline"), seen, agent),
            read_arm(path.parent, row.get("optimized"), seen, agent),
        ))
    cache_note = "\nCodex no desglosa escritura de caché en esta captura." if agent == "codex" else ""
    return f"Agente: {agent}\nModelo declarado: {model}\n\n{summarize(pairs)}{cache_note}"


def summarize(pairs: list[Pair]) -> str:
    lines = [f"Pares comparados: {len(pairs)}"]
    for label, arms in (
        ("Base", [pair.baseline for pair in pairs]),
        ("Optimizado", [pair.optimized for pair in pairs]),
    ):
        success = sum(arm.passed for arm in arms)
        calls = [call for arm in arms for call in arm.calls]
        uncached, write, read, output = (sum(values) for values in zip(*(call.usage for call in calls)))
        total = uncached + write + read + output
        costs = [call.usd for call in calls]
        cost = sum(costs, Decimal(0)) if all(value is not None for value in costs) else None
        lines.extend([
            "",
            f"{label} · {success}/{len(arms)} tareas resueltas",
            f"Entrada sin caché: {uncached:,} · Escritura caché: {write:,} · Lectura caché: {read:,}",
            f"Salida: {output:,} · Tokens totales: {total:,}",
            f"Tokens por tarea resuelta: {total / success:,.1f}" if success else
            "Tokens por tarea resuelta: sin dato",
            f"Coste estimado total (USD): {cost:.6f}" if cost is not None else
            "Coste estimado total: faltan datos",
        ])
        if cost is not None and success:
            lines.append(f"Coste estimado por tarea resuelta (USD): {cost / success:.6f}")

    transitions = [(pair.label, pair.baseline.passed, pair.optimized.passed) for pair in pairs]
    regressions = [label for label, base, opt in transitions if base and not opt]
    gained = [label for label, base, opt in transitions if opt and not base]
    lines.append(f"\nTareas con éxito solo en base: {', '.join(regressions) or 'ninguna'}")
    lines.append(f"Tareas con éxito solo en optimizado: {', '.join(gained) or 'ninguna'}")
    lines.append("Los tokens de caché cuentan como tokens y pueden tener un precio distinto.")
    return "\n".join(lines)


def demo_report() -> str:
    first = Pair(
        "arranque-1",
        Arm(True, (Measurement((1200, 600, 3400, 480), Decimal("0.017")),)),
        Arm(True, (
            Measurement((900, 420, 2200, 370), Decimal("0.013")),
            Measurement((150, 0, 0, 32), Decimal("0.001")),
        )),
    )
    second = Pair(
        "pruebas-1",
        Arm(True, (Measurement((1700, 900, 4600, 650), Decimal("0.023")),)),
        Arm(True, (Measurement((1000, 500, 3100, 530), Decimal("0.017")),)),
    )
    return summarize([first, second])
