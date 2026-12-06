"""Fixture registry and deterministic scoring for self-improvement candidates.

Fixtures are immutable JSON objects identified by a SHA-256 digest. A fixture records the
artifact kind it evaluates (``compaction_prompt``, ``diagnostic_policy`` or
``verification_strategy``), a category, the cases with their expected/observed scores, and
whether the fixture is a holdout that the proposer never saw.

Scoring is deterministic and reuses the project's existing executor primitives:

- ``diagnostic_policy`` uses ``discovery.cost`` (and ``discovery.apply_policy``).
- ``verification_strategy`` uses ``local_checks.check_content`` on failure cases and penalises
  the score by the strategy cost.
- ``compaction_prompt`` uses ``local_checks.check_content`` with ``contains_text``,
  ``json_object`` and ``html_links`` expectations.

No new dependencies: the module is stdlib pure (``hashlib``, ``json``, ``dataclasses``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, MutableMapping, Sequence

from .acceptance import digest
from .discovery import TRAINING_CASES, VALIDATION_CASES, apply_policy, cost as diagnostic_cost
from .learning import BATCH_SIZE
from .local_checks import CHECK_KINDS, LocalCheck, check_content

FIXTURE_VERSION = 1
ARTIFACT_KINDS = ("compaction_prompt", "diagnostic_policy", "verification_strategy")
COMPACTION_CHECK_KINDS = ("contains_text", "json_object", "html_links")
CONTENT_CHECK_KINDS = tuple(kind for kind in CHECK_KINDS if kind != "file_exists")
OUTCOMES = ("passed", "failed")
DEFAULT_VERIFICATION_MAX_COST = 10


@dataclass(frozen=True)
class FixtureCase:
    """One evaluation case with its expected and observed score in [0, 1]."""

    name: str
    expected: float
    observed: float
    payload: dict

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "expected": round(float(self.expected), 6),
            "observed": round(float(self.observed), 6),
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "FixtureCase":
        if not isinstance(data, Mapping):
            raise ValueError("Cada caso de una fixture debe ser un objeto JSON.")
        for key in ("name", "expected", "observed", "payload"):
            if key not in data:
                raise ValueError(f"El caso de fixture no incluye el campo obligatorio '{key}'.")
        return cls(data["name"], data["expected"], data["observed"], data["payload"])


@dataclass(frozen=True)
class Fixture:
    """A frozen, digest-versioned fixture."""

    id: str
    artifact: str
    category: str
    cases: tuple[FixtureCase, ...]
    holdout: bool
    digest: str
    scores_digest: str
    version: int = FIXTURE_VERSION

    def scores(self) -> dict[str, list[float]]:
        """Observed case scores grouped by category, ready for the acceptance gate."""
        return {self.category: [float(case.observed) for case in self.cases]}

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "id": self.id,
            "artifact": self.artifact,
            "category": self.category,
            "holdout": self.holdout,
            "digest": self.digest,
            "scores_digest": self.scores_digest,
            "cases": [case.as_dict() for case in self.cases],
        }


@dataclass(frozen=True)
class CaseEvaluation:
    """Score obtained by a candidate on one fixture case."""

    name: str
    expected: float
    observed: float
    score: float
    evidence: str

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "expected": round(float(self.expected), 6),
            "observed": round(float(self.observed), 6),
            "score": round(float(self.score), 6),
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class Evaluation:
    """Result of scoring a candidate against the holdout cases of a fixture."""

    fixture_id: str
    artifact: str
    category: str
    cases: tuple[CaseEvaluation, ...]
    score: float
    scores: dict[str, list[float]]
    digest: str
    holdout: bool

    def as_dict(self) -> dict:
        return {
            "fixture_id": self.fixture_id,
            "artifact": self.artifact,
            "category": self.category,
            "holdout": self.holdout,
            "score": round(float(self.score), 6),
            "digest": self.digest,
            "scores": {
                category: [round(float(value), 6) for value in values]
                for category, values in self.scores.items()
            },
            "cases": [case.as_dict() for case in self.cases],
        }


@dataclass(frozen=True)
class HoldoutSplit:
    """The 6/3 evaluation split: cases the proposer saw and cases it did not see."""

    artifact: str
    category: str
    seen: tuple[FixtureCase, ...]
    holdout: tuple[FixtureCase, ...]
    seen_digest: str
    holdout_digest: str

    def as_dict(self) -> dict:
        return {
            "artifact": self.artifact,
            "category": self.category,
            "training_cases": len(self.seen),
            "validation_cases": len(self.holdout),
            "seen_digest": self.seen_digest,
            "holdout_digest": self.holdout_digest,
            "seen": [case.name for case in self.seen],
            "holdout": [case.name for case in self.holdout],
        }


def _sha256_json(value: object) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _score(value: object, label: str) -> float:
    if type(value) not in (int, float) or not 0.0 <= float(value) <= 1.0:
        raise ValueError(f"La puntuación {label} debe ser un número entre 0 y 1.")
    return float(value)


def _json_object(value: object, label: str) -> dict:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} debe ser un objeto JSON.")
    try:
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError(f"{label} debe ser serializable como JSON.") from None
    return dict(value)


def _normalize_case(case: FixtureCase) -> FixtureCase:
    if not isinstance(case, FixtureCase):
        raise ValueError("Cada caso de la fixture debe ser un FixtureCase.")
    if (
        not isinstance(case.name, str)
        or not case.name.strip()
        or case.name != case.name.strip()
        or len(case.name) > 120
    ):
        raise ValueError("El nombre de cada caso debe ser un texto de 1 a 120 caracteres sin espacios en los extremos.")
    return FixtureCase(
        name=case.name,
        expected=_score(case.expected, f"esperada del caso '{case.name}'"),
        observed=_score(case.observed, f"observada del caso '{case.name}'"),
        payload=_json_object(case.payload, f"El payload del caso '{case.name}'"),
    )


def _normalize_cases(cases: Sequence[FixtureCase]) -> tuple[FixtureCase, ...]:
    if isinstance(cases, (str, bytes)) or not isinstance(cases, (list, tuple)):
        raise ValueError("Los casos de una fixture deben ser una lista o tupla de FixtureCase.")
    normalized = tuple(_normalize_case(case) for case in cases)
    if not normalized:
        raise ValueError("Cada fixture necesita al menos un caso.")
    names = [case.name for case in normalized]
    if len(set(names)) != len(names):
        raise ValueError("Los nombres de los casos deben ser únicos dentro de la fixture.")
    return normalized


def _canonical_cases(cases: Sequence[FixtureCase]) -> tuple[FixtureCase, ...]:
    return tuple(sorted(cases, key=lambda case: case.name))


def _scores_digest(category: str, cases: Sequence[FixtureCase]) -> str:
    return digest({category: [case.observed for case in _canonical_cases(cases)]})


def _fixture_digest(artifact: str, category: str, cases: Sequence[FixtureCase], holdout: bool) -> str:
    canonical = _canonical_cases(cases)
    return _sha256_json({
        "version": FIXTURE_VERSION,
        "artifact": artifact,
        "category": category,
        "holdout": holdout,
        "scores_digest": _scores_digest(category, canonical),
        "cases": [case.as_dict() for case in canonical],
    })


def _fixture_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 120
        or value != value.strip()
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("El id de la fixture debe ser un texto de 1 a 120 caracteres sin espacios en los extremos.")
    return value


def register_fixture(
    artifact: str,
    category: str,
    cases: Sequence[FixtureCase],
    *,
    fixture_id: str | None = None,
    holdout: bool = False,
    registry: MutableMapping[str, Fixture] | None = None,
) -> Fixture:
    """Validate and register a fixture, returning its frozen, digest-versioned form.

    If ``registry`` is provided, the fixture is stored by id and a duplicate id with different
    content raises ``ValueError``. The registry can be persisted with :func:`save_fixtures`.
    """
    if artifact not in ARTIFACT_KINDS:
        raise ValueError(
            "El tipo de artefacto debe ser compaction_prompt, diagnostic_policy o verification_strategy."
        )
    if (
        not isinstance(category, str)
        or not category.strip()
        or category != category.strip()
        or len(category) > 120
    ):
        raise ValueError("La categoría de la fixture debe ser un texto no vacío sin espacios en los extremos.")
    if type(holdout) is not bool:
        raise ValueError("holdout debe ser verdadero o falso.")
    normalized = _normalize_cases(cases)
    scores_digest = _scores_digest(category, normalized)
    fixture_digest = _fixture_digest(artifact, category, normalized, holdout)
    identifier = _fixture_id(fixture_id) if fixture_id is not None else f"{artifact}-{fixture_digest[:16]}"
    fixture = Fixture(
        id=identifier,
        artifact=artifact,
        category=category,
        cases=normalized,
        holdout=holdout,
        digest=fixture_digest,
        scores_digest=scores_digest,
    )
    if registry is not None:
        if not isinstance(registry, MutableMapping):
            raise ValueError("El registro de fixtures debe ser un diccionario.")
        previous = registry.get(identifier)
        if previous is not None and previous.digest != fixture.digest:
            raise ValueError(f"La fixture '{identifier}' ya existe con otro contenido.")
        registry[identifier] = fixture
    return fixture


def _fixture_from_dict(data: object) -> Fixture:
    if not isinstance(data, Mapping):
        raise ValueError("Cada fixture del registro debe ser un objeto JSON.")
    if data.get("version") != FIXTURE_VERSION:
        raise ValueError("La versión de la fixture no es compatible.")
    known = {"version", "id", "artifact", "category", "cases", "holdout", "digest", "scores_digest"}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ValueError(
            f"La fixture '{data.get('id', '?')}' incluye campos desconocidos: {', '.join(unknown)}."
        )
    for key in ("id", "artifact", "category", "cases", "holdout", "digest", "scores_digest"):
        if key not in data:
            raise ValueError(f"La fixture no incluye el campo obligatorio '{key}'.")
    if not isinstance(data["cases"], (list, tuple)):
        raise ValueError("Los casos de una fixture deben ser una lista.")
    cases = _normalize_cases(tuple(FixtureCase.from_dict(case) for case in data["cases"]))
    if type(data["holdout"]) is not bool:
        raise ValueError("holdout debe ser verdadero o falso.")
    fixture = register_fixture(
        data["artifact"],
        data["category"],
        cases,
        fixture_id=data["id"],
        holdout=data["holdout"],
    )
    if fixture.digest != data["digest"]:
        raise ValueError(f"El digest de la fixture '{fixture.id}' no coincide con su contenido.")
    if fixture.scores_digest != data["scores_digest"]:
        raise ValueError(f"El digest de puntuaciones de la fixture '{fixture.id}' no coincide.")
    return fixture


def save_fixtures(path: str | Path, fixtures: Mapping[str, Fixture] | Sequence[Fixture]) -> Path:
    """Write a versioned JSON fixture registry and return its path."""
    values = list(fixtures.values()) if isinstance(fixtures, Mapping) else list(fixtures)
    for fixture in values:
        if not isinstance(fixture, Fixture):
            raise ValueError("El registro solo puede contener fixtures.")
    identifiers = [fixture.id for fixture in values]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("El registro de fixtures no puede repetir ids.")
    payload = [fixture.as_dict() for fixture in sorted(values, key=lambda fixture: fixture.id)]
    body = {"version": FIXTURE_VERSION, "fixtures": payload}
    data = {**body, "registry_digest": _sha256_json(body)}
    target = Path(path)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return target


def load_fixtures(path: str | Path) -> dict[str, Fixture]:
    """Read and verify a versioned JSON fixture registry, returning it by id."""
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"No se pudo leer el registro de fixtures: {target}.") from error
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("El registro de fixtures no contiene JSON válido.") from None
    if not isinstance(data, Mapping):
        raise ValueError("El registro de fixtures debe ser un objeto JSON.")
    if data.get("version") != FIXTURE_VERSION:
        raise ValueError("La versión del registro de fixtures no es compatible.")
    payload = data.get("fixtures")
    if not isinstance(payload, list):
        raise ValueError("El registro de fixtures debe incluir una lista 'fixtures'.")
    body = {"version": data["version"], "fixtures": payload}
    if data.get("registry_digest") != _sha256_json(body):
        raise ValueError("El digest del registro de fixtures no coincide con su contenido.")
    registry: dict[str, Fixture] = {}
    for item in payload:
        fixture = _fixture_from_dict(item)
        if fixture.id in registry:
            raise ValueError(f"La fixture '{fixture.id}' está repetida en el registro.")
        registry[fixture.id] = fixture
    return registry


def holdout_split(fixtures: Fixture | Sequence[Fixture]) -> HoldoutSplit:
    """Split fixtures into the 6 cases the proposer saw and the 3 holdout cases it did not.

    The split follows ``discovery.py`` (``TRAINING_CASES=6`` / ``VALIDATION_CASES=3``) and the
    prospective third flow of ``learning.BATCH_SIZE``. Fixtures marked ``holdout=True`` supply the
    validation cases; the rest supply the training cases.
    """
    if isinstance(fixtures, Fixture):
        fixtures = (fixtures,)
    if isinstance(fixtures, (str, bytes)):
        raise ValueError("El split de evaluación necesita una lista de fixtures.")
    items = tuple(fixtures)
    if not items:
        raise ValueError("El split de evaluación necesita al menos una fixture.")
    if any(not isinstance(fixture, Fixture) for fixture in items):
        raise ValueError("El split de evaluación solo acepta fixtures.")
    artifacts = {fixture.artifact for fixture in items}
    if len(artifacts) != 1:
        raise ValueError("El split de evaluación debe usar el mismo tipo de artefacto.")
    categories = {fixture.category for fixture in items}
    if len(categories) != 1:
        raise ValueError("El split de evaluación debe usar la misma categoría.")
    seen = tuple(case for fixture in items if not fixture.holdout for case in fixture.cases)
    holdout = tuple(case for fixture in items if fixture.holdout for case in fixture.cases)
    if len(seen) != TRAINING_CASES:
        raise ValueError(
            f"El split 6/3 necesita exactamente {TRAINING_CASES} casos vistos; hay {len(seen)}."
        )
    if len(holdout) != VALIDATION_CASES or len(holdout) != BATCH_SIZE:
        raise ValueError(
            f"El split 6/3 necesita exactamente {VALIDATION_CASES} casos holdout; hay {len(holdout)}."
        )
    overlapping = {case.name for case in seen} & {case.name for case in holdout}
    if overlapping:
        raise ValueError(
            "El holdout no puede repetir casos vistos: " + ", ".join(sorted(overlapping)) + "."
        )
    category = next(iter(categories))
    return HoldoutSplit(
        artifact=next(iter(artifacts)),
        category=category,
        seen=seen,
        holdout=holdout,
        seen_digest=digest({category: [case.observed for case in seen]}),
        holdout_digest=digest({category: [case.observed for case in holdout]}),
    )


def _compaction_text(candidate: object, case_name: str) -> str:
    if isinstance(candidate, str):
        return candidate
    if not isinstance(candidate, Mapping):
        raise ValueError("El candidato de compactación debe ser texto o un objeto con 'outputs'.")
    outputs = candidate.get("outputs")
    if outputs is not None:
        if not isinstance(outputs, Mapping):
            raise ValueError("El campo 'outputs' debe asociar cada caso con su texto de compactación.")
        if case_name not in outputs:
            raise ValueError(f"El candidato no incluye una salida para el caso '{case_name}'.")
        value = outputs[case_name]
    else:
        value = candidate.get("content", candidate.get("output", candidate.get("text")))
    if not isinstance(value, str):
        raise ValueError(f"La salida de compactación del caso '{case_name}' debe ser texto.")
    return value


def _compaction_checks(case: FixtureCase) -> tuple[LocalCheck, ...]:
    checks = case.payload.get("checks")
    if not isinstance(checks, (list, tuple)) or not checks:
        raise ValueError(f"El caso '{case.name}' necesita al menos una comprobación de compactación.")
    result = []
    for item in checks:
        if not isinstance(item, Mapping):
            raise ValueError(f"Cada comprobación del caso '{case.name}' debe ser un objeto JSON.")
        kind = item.get("kind")
        if kind not in COMPACTION_CHECK_KINDS:
            raise ValueError(
                f"La comprobación del caso '{case.name}' debe ser contains_text, json_object o html_links."
            )
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise ValueError(f"El texto de la comprobación del caso '{case.name}' debe ser texto.")
        if kind == "contains_text" and not text:
            raise ValueError(f"La comprobación contains_text del caso '{case.name}' necesita 'text'.")
        result.append(LocalCheck(kind, case.name, text))
    return tuple(result)


def _diagnostic_orders(candidate: object) -> tuple[Sequence[str], ...]:
    if not isinstance(candidate, Mapping):
        raise ValueError("La política de diagnóstico debe ser un objeto JSON.")
    if "order" in candidate:
        orders: tuple[Sequence[str], ...] = (candidate["order"],)
    elif "signal" in candidate:
        signal = candidate["signal"]
        if not isinstance(signal, str) or not signal.strip():
            raise ValueError("La señal de la política de diagnóstico debe ser un texto no vacío.")
        orders = (candidate.get("present"), candidate.get("absent"))
    else:
        raise ValueError("La política de diagnóstico necesita 'order' o 'signal' con 'present' y 'absent'.")
    for order in orders:
        if not isinstance(order, (list, tuple)) or not order:
            raise ValueError("Cada orden de la política de diagnóstico debe ser una lista no vacía.")
        if any(not isinstance(name, str) or not name for name in order):
            raise ValueError("Cada comprobación del orden debe ser un texto no vacío.")
        if len(set(order)) != len(order):
            raise ValueError("Un orden de diagnóstico no puede repetir comprobaciones.")
    return orders


def _diagnostic_checks(case: FixtureCase) -> dict:
    checks = case.payload.get("checks")
    if not isinstance(checks, Mapping) or not checks:
        raise ValueError(f"El caso '{case.name}' necesita un objeto 'checks' con mediciones.")
    result = {}
    for name, item in checks.items():
        if not isinstance(name, str) or not name:
            raise ValueError(f"El caso '{case.name}' tiene una comprobación sin nombre.")
        if not isinstance(item, Mapping):
            raise ValueError(f"La comprobación '{name}' del caso '{case.name}' debe ser un objeto JSON.")
        passed = item.get("passed")
        spent = item.get("cost")
        if type(passed) is not bool:
            raise ValueError(f"La comprobación '{name}' del caso '{case.name}' necesita 'passed' booleano.")
        if type(spent) is not int or spent < 1:
            raise ValueError(f"La comprobación '{name}' del caso '{case.name}' necesita un coste entero positivo.")
        result[name] = {"passed": passed, "cost": spent}
    return result


def _score_diagnostic_case(candidate: object, case: FixtureCase) -> tuple[float, str]:
    orders = _diagnostic_orders(candidate)
    checks = _diagnostic_checks(case)
    signals = case.payload.get("signals", [])
    if not isinstance(signals, (list, tuple)) or any(not isinstance(signal, str) for signal in signals):
        raise ValueError(f"Las señales del caso '{case.name}' deben ser una lista de textos.")
    for order in orders:
        missing = [name for name in order if name not in checks]
        if missing:
            raise ValueError(
                f"La política de diagnóstico menciona comprobaciones que no existen en '{case.name}': "
                + ", ".join(missing)
            )
    max_cost = case.payload.get("max_cost", sum(item["cost"] for item in checks.values()))
    if type(max_cost) is not int or max_cost < 1:
        raise ValueError(f"El coste máximo del caso '{case.name}' debe ser un entero positivo.")
    spent = diagnostic_cost(apply_policy(dict(candidate), list(signals)), checks)
    score = max(0.0, min(1.0, 1.0 - spent / max_cost))
    return score, f"coste {spent}/{max_cost}."


def _verification_strategy(candidate: object) -> tuple[tuple[LocalCheck, ...], int]:
    if not isinstance(candidate, Mapping):
        raise ValueError("La estrategia de verificación debe ser un objeto JSON.")
    items = candidate.get("checks")
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError("La estrategia de verificación necesita al menos una comprobación.")
    checks = []
    for item in items:
        if not isinstance(item, Mapping):
            raise ValueError("Cada comprobación de la estrategia debe ser un objeto JSON.")
        kind = item.get("kind")
        if kind not in CONTENT_CHECK_KINDS:
            raise ValueError(
                "Cada comprobación de la estrategia debe ser json_object, contains_text, "
                "html_links o html_editorial."
            )
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise ValueError("El texto de una comprobación de la estrategia debe ser texto.")
        if kind == "contains_text" and not text:
            raise ValueError("La comprobación contains_text de la estrategia necesita 'text'.")
        checks.append(LocalCheck(kind, "<fixture>", text))
    strategy_cost = candidate.get("cost", len(checks))
    if type(strategy_cost) is not int or strategy_cost < 1:
        raise ValueError("El coste de la estrategia de verificación debe ser un entero positivo.")
    return tuple(checks), strategy_cost


def _verification_case(case: FixtureCase) -> tuple[str, str, int]:
    content = case.payload.get("content")
    if not isinstance(content, str):
        raise ValueError(f"El caso '{case.name}' necesita 'content' de texto para verificar.")
    expected = case.payload.get("expected_outcome")
    if expected not in OUTCOMES:
        raise ValueError(f"El caso '{case.name}' necesita 'expected_outcome' igual a 'passed' o 'failed'.")
    max_cost = case.payload.get("max_cost", DEFAULT_VERIFICATION_MAX_COST)
    if type(max_cost) is not int or max_cost < 1:
        raise ValueError(f"El coste máximo del caso '{case.name}' debe ser un entero positivo.")
    return content, expected, max_cost


def evaluate_candidate(
    candidate: object,
    fixture: Fixture,
    *,
    cases: Sequence[FixtureCase] | None = None,
) -> Evaluation:
    """Score a candidate against a fixture's holdout cases.

    By default only fixtures marked ``holdout=True`` can be evaluated, because the acceptance
    gate must use cases the proposer never saw. Pass ``cases`` explicitly to score a subset
    that belongs to the fixture (for example ``holdout_split(...).holdout``).
    """
    if not isinstance(fixture, Fixture):
        raise ValueError("La evaluación necesita una fixture registrada.")
    if cases is None:
        if not fixture.holdout:
            raise ValueError("La evaluación del gate solo usa fixtures holdout que el proponente no vio.")
        selected = fixture.cases
    else:
        requested = _normalize_cases(cases)
        known = {case.name: case for case in fixture.cases}
        unknown = [case.name for case in requested if case.name not in known]
        if unknown:
            raise ValueError(
                f"Los casos {', '.join(unknown)} no pertenecen a la fixture '{fixture.id}'."
            )
        selected = tuple(known[case.name] for case in requested)
    records: list[CaseEvaluation] = []
    gate_scores: list[float] = []
    if fixture.artifact == "compaction_prompt":
        for case in selected:
            content = _compaction_text(candidate, case.name)
            checks = _compaction_checks(case)
            passed = sum(check_content(check, content)[0] == "passed" for check in checks)
            score = passed / len(checks)
            records.append(CaseEvaluation(case.name, case.expected, case.observed, score,
                                          f"{passed}/{len(checks)} comprobaciones de compactación."))
            gate_scores.append(score)
        aggregate = sum(gate_scores) / len(gate_scores)
    elif fixture.artifact == "diagnostic_policy":
        for case in selected:
            score, evidence = _score_diagnostic_case(candidate, case)
            records.append(CaseEvaluation(case.name, case.expected, case.observed, score, evidence))
            gate_scores.append(score)
        aggregate = sum(gate_scores) / len(gate_scores)
    elif fixture.artifact == "verification_strategy":
        checks, strategy_cost = _verification_strategy(candidate)
        detections: list[float] = []
        failures = 0
        max_cost = 1
        for case in selected:
            content, expected, case_max = _verification_case(case)
            max_cost = max(max_cost, case_max)
            failed = any(check_content(check, content)[0] == "failed" for check in checks)
            if expected == "failed":
                failures += 1
                score = 1.0 if failed else 0.0
                detections.append(score)
                evidence = "fallo detectado." if failed else "fallo no detectado."
            else:
                score = 0.0 if failed else 1.0
                evidence = "falso positivo." if failed else "sin falso positivo."
            records.append(CaseEvaluation(case.name, case.expected, case.observed, score, evidence))
            gate_scores.append(score)
        if not failures:
            raise ValueError("La fixture de verificación necesita al menos un caso con resultado esperado 'failed'.")
        penalty = max(0.0, 1.0 - min(strategy_cost / max_cost, 1.0))
        aggregate = (sum(detections) / failures) * penalty
    else:
        raise ValueError("El tipo de artefacto de la fixture no es compatible.")
    scores = {fixture.category: gate_scores}
    return Evaluation(
        fixture_id=fixture.id,
        artifact=fixture.artifact,
        category=fixture.category,
        cases=tuple(records),
        score=aggregate,
        scores=scores,
        digest=digest(scores),
        holdout=fixture.holdout,
    )


__all__ = [
    "ARTIFACT_KINDS",
    "COMPACTION_CHECK_KINDS",
    "CaseEvaluation",
    "Evaluation",
    "FIXTURE_VERSION",
    "Fixture",
    "FixtureCase",
    "HoldoutSplit",
    "evaluate_candidate",
    "holdout_split",
    "load_fixtures",
    "register_fixture",
    "save_fixtures",
]
