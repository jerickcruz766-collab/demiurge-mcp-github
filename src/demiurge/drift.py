"""Deterministic drift monitor built from signals Demiurge already measures.

The monitor never runs a model of its own: it reads the hard observations produced by the
existing modules and combines them into one 0-100 score per step.

Signals and weights (additive, capped at 100):

==========  ======  ==========================================================
Señal       Puntos  Se activa cuando
==========  ======  ==========================================================
learning       60   ``status == "retired"`` o ``negative_run >= 2``
discovery      55   ``losses >= 2`` o ``status == "retired"``
cognition      55   ``discrepancy >= 0.20`` o ``changing``
workflow       60   ``failures >= 3`` o algún ``failure_counts[*] >= 3``
==========  ======  ==========================================================

Each threshold is already a hard, observed event, so any single signal reaches the default
threshold of 55. Combining signals only raises the severity (up to 100). A clean session scores 0.

Escalation is opt-in (``DEMIURGE_DRIFT_ON=1``), capped at 3 per session, and reserves local quota
in the ledger *before* calling the provider. The remote call is bounded to
``CONSULT_MAX_TOKENS=512`` and is injected as a callable so the flow can be tested without network.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .client import ProviderError, Reply
from .ledger import Ledger
from .router import CONSULT_MAX_CHARS, CONSULT_MAX_TOKENS

DEFAULT_THRESHOLD = 55
MAX_ESCALATIONS = 3
DEFAULT_ESCALATION_PROVIDER = "escalation"

LEARNING_NEGATIVE_RUN = 2
DISCOVERY_LOSSES = 2
COGNITION_DISCREPANCY = 0.20
WORKFLOW_FAILURES = 3

# Documented, deterministic weights. Each active signal adds its points; the total is capped.
SIGNAL_WEIGHTS: dict[str, int] = {
    "learning": 60,
    "discovery": 55,
    "cognition": 55,
    "workflow": 60,
}
SIGNAL_ORDER: tuple[str, ...] = tuple(SIGNAL_WEIGHTS)

DRIFT_ENV = "DEMIURGE_DRIFT_ON"


@dataclass(frozen=True)
class DriftScore:
    """Frozen 0-100 drift score for one step, with the signals that contributed."""

    value: int
    threshold: int
    exceeded: bool
    signals: tuple[str, ...]
    contributions: dict[str, int]

    @property
    def score(self) -> int:
        """Alias used by the MCP response shape."""
        return self.value

    def as_dict(self) -> dict:
        return {
            "score": self.value,
            "threshold": self.threshold,
            "exceeded": self.exceeded,
            "signals": list(self.signals),
            "contributions": dict(self.contributions),
        }


@dataclass
class DriftSession:
    """Mutable per-session escalation counter. At most `limit` escalations are allowed."""

    escalations: int = 0
    limit: int = MAX_ESCALATIONS

    def __post_init__(self) -> None:
        if type(self.escalations) is not int or self.escalations < 0:
            raise ValueError("El contador de escalaciones debe ser un entero no negativo.")
        if type(self.limit) is not int or not 1 <= self.limit <= 10:
            raise ValueError("El tope de escalaciones por sesión debe estar entre 1 y 10.")


_DEFAULT_SESSION = DriftSession()


def reset_session() -> None:
    """Reset the process-wide session budget (useful between explicit test runs)."""
    global _DEFAULT_SESSION
    _DEFAULT_SESSION = DriftSession()


def _count(name: str, field: str, value: Any, maximum: int = 50) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"El campo '{field}' de la señal '{name}' debe ser un entero entre 0 y {maximum}.")
    return value


def _learning_active(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("La señal 'learning' debe ser un booleano o un diccionario medido.")
    status = value.get("status")
    if status is not None and status not in ("learning", "active", "retired"):
        raise ValueError("El estado de 'learning' debe ser learning, active o retired.")
    negative_run = _count("learning", "negative_run", value.get("negative_run", 0))
    return status == "retired" or negative_run >= LEARNING_NEGATIVE_RUN


def _discovery_active(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("La señal 'discovery' debe ser un booleano o un diccionario medido.")
    status = value.get("status")
    if status is not None and status not in ("collecting", "evaluating", "adapted", "retired", "paused"):
        raise ValueError("El estado de 'discovery' debe ser collecting, evaluating, adapted, retired o paused.")
    losses = _count("discovery", "losses", value.get("losses", 0))
    return status == "retired" or losses >= DISCOVERY_LOSSES


def _cognition_active(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("La señal 'cognition' debe ser un booleano o un diccionario medido.")
    status = value.get("status")
    if status is not None and status not in ("available", "paused", "changing"):
        raise ValueError("El estado de 'cognition' debe ser available, paused o changing.")
    changing = value.get("changing", False)
    if not isinstance(changing, bool):
        raise ValueError("El campo 'changing' de la señal 'cognition' debe ser booleano.")
    discrepancy = value.get("discrepancy", 0.0)
    if type(discrepancy) not in (int, float) or not 0.0 <= float(discrepancy) <= 1.0:
        raise ValueError("La discrepancia de 'cognition' debe ser un número entre 0 y 1.")
    return changing or status == "changing" or float(discrepancy) >= COGNITION_DISCREPANCY


def _workflow_active(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("La señal 'workflow' debe ser un booleano o un diccionario medido.")
    failures = max(
        _count("workflow", "failures", value.get("failures", 0)),
        _count("workflow", "repeated_failures", value.get("repeated_failures", 0)),
    )
    counts = value.get("failure_counts")
    if counts is not None:
        if not isinstance(counts, Mapping):
            raise ValueError("El campo 'failure_counts' de la señal 'workflow' debe ser un diccionario.")
        for task, count in counts.items():
            failures = max(failures, _count("workflow", f"failure_counts[{task}]", count))
    return failures >= WORKFLOW_FAILURES


_SIGNAL_CHECKERS: dict[str, Callable[[Any], bool]] = {
    "learning": _learning_active,
    "discovery": _discovery_active,
    "cognition": _cognition_active,
    "workflow": _workflow_active,
}


def _validate_threshold(threshold: Any) -> int:
    if type(threshold) is not int or not 0 <= threshold <= 100:
        raise ValueError("El umbral de desvío debe ser un entero entre 0 y 100.")
    return threshold


def score(signals: Mapping[str, Any] | None = None, threshold: int = DEFAULT_THRESHOLD) -> DriftScore:
    """Combine already-measured signals into a deterministic 0-100 drift score.

    `signals` maps a module name (learning, discovery, cognition, workflow) to either a boolean
    or the measured dictionary/state fragment from that module. Missing signals count as inactive.
    """
    threshold = _validate_threshold(threshold)
    if signals is None:
        signals = {}
    if not isinstance(signals, Mapping):
        raise ValueError("Las señales de desvío deben ser un diccionario por módulo.")
    unknown = sorted(str(name) for name in signals if name not in SIGNAL_WEIGHTS)
    if unknown:
        raise ValueError(f"Señal de desvío desconocida: {', '.join(unknown)}.")

    active: list[str] = []
    contributions: dict[str, int] = {}
    for name in SIGNAL_ORDER:
        if name not in signals:
            continue
        if _SIGNAL_CHECKERS[name](signals[name]):
            active.append(name)
            contributions[name] = SIGNAL_WEIGHTS[name]

    value = min(100, sum(contributions.values()))
    return DriftScore(value, threshold, value >= threshold, tuple(active), contributions)


def _enabled(environ: Mapping[str, str] | None) -> bool:
    return (os.environ if environ is None else environ).get(DRIFT_ENV) == "1"


def _default_provider(ledger: Ledger | None) -> str:
    if ledger is None:
        return DEFAULT_ESCALATION_PROVIDER
    from .router import delegated_profiles

    profiles = delegated_profiles(ledger)
    return profiles[0].provider if profiles else ""


def _router_consult(ledger: Ledger, provider_id: str) -> Callable[..., Any]:
    """Build the production consult callable. Tests inject a fake instead."""

    def invoke(prompt: str, *, max_tokens: int = CONSULT_MAX_TOKENS) -> Any:
        if max_tokens != CONSULT_MAX_TOKENS:
            raise ValueError(f"La consulta de escalado usa {CONSULT_MAX_TOKENS} tokens de salida.")
        from .router import consult as router_consult

        return asyncio.run(router_consult(ledger, prompt, 1, provider_id))

    return invoke


def _build_prompt(step_summary: str, authorized_goal: str, prompt: str) -> str:
    text = prompt.strip()
    if not text:
        parts = []
        if authorized_goal.strip():
            parts.append(f"Objetivo autorizado: {authorized_goal.strip()}")
        if step_summary.strip():
            parts.append(f"Paso observado: {step_summary.strip()}")
        if not parts:
            raise ValueError("Indica el paso observado y el objetivo autorizado para pedir la escalada.")
        parts.append("Indica si el paso se desvía de lo autorizado y propone una corrección breve.")
        text = "\n".join(parts)
    if not 1 <= len(text) <= CONSULT_MAX_CHARS:
        raise ValueError(f"La consulta de escalado debe tener entre 1 y {CONSULT_MAX_CHARS} caracteres.")
    return text


def _reply_fields(result: Any) -> tuple[str | None, str | None, str | None, int | None, int | None]:
    """Extract text, provider, model and reported tokens from a fake or router reply."""
    if isinstance(result, str):
        return result, None, None, None, None
    if isinstance(result, Mapping):
        items: list[Mapping[str, Any]] = [result]
    elif isinstance(result, (list, tuple)):
        items = [item for item in result if isinstance(item, Mapping)]
    else:
        return None, None, None, None, None

    text = provider = model = None
    input_tokens = output_tokens = None
    for item in items:
        if item.get("ok") is False:
            continue
        candidate = item.get("text") or item.get("advice")
        if candidate and text is None:
            text = str(candidate)
        provider = provider or item.get("provider")
        model = model or item.get("model")
        if input_tokens is None and type(item.get("input_tokens")) is int:
            input_tokens = item["input_tokens"]
        if output_tokens is None and type(item.get("output_tokens")) is int:
            output_tokens = item["output_tokens"]
    return text, provider, model, input_tokens, output_tokens


def maybe_escalate(
    signals: Mapping[str, Any] | None = None,
    *,
    quota_reserve: Callable[[str], Any] | None = None,
    consult: Callable[..., Any] | None = None,
    ledger: Ledger | None = None,
    provider: str = "",
    prompt: str = "",
    step_summary: str = "",
    authorized_goal: str = "",
    threshold: int = DEFAULT_THRESHOLD,
    session: DriftSession | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict:
    """Score a step and, when opted in and over threshold, escalate within quota.

    `quota_reserve(provider)` must reserve an attempt in the ledger (the existing `Ledger.reserve`
    is reused when only `ledger` is passed) and raise `ProviderError` when quota is unavailable.
    `consult(prompt, *, max_tokens)` performs the remote call; tests pass a fake to avoid network.
    """
    session = session or _DEFAULT_SESSION
    if not isinstance(session, DriftSession):
        raise ValueError("La sesión de desvío debe ser un DriftSession.")
    current = score(signals, threshold)
    response: dict[str, Any] = {
        **current.as_dict(),
        "escalated": False,
        "reason": "aligned",
        "provider": None,
        "model": None,
        "advice": None,
        "session_escalations": session.escalations,
        "max_escalations": session.limit,
        "external_requests": 0,
    }
    if not _enabled(environ):
        return {**response, "reason": "disabled"}
    if not current.exceeded:
        return response
    if session.escalations >= session.limit:
        return {**response, "reason": "session_limit"}

    chosen_provider = provider or _default_provider(ledger)
    if not chosen_provider:
        return {**response, "reason": "no_provider",
                "message": "Activa un proveedor para escalar el desvío."}
    # Build and validate the prompt BEFORE reserving quota or counting the escalation, so an
    # invalid input never spends an attempt.
    text = _build_prompt(step_summary, authorized_goal, prompt)
    if quota_reserve is None:
        if ledger is None:
            raise ValueError("Inyecta quota_reserve o un ledger para reservar cuota antes de escalar.")
        quota_reserve = lambda provider_id: ledger.reserve(provider_id, remote=True)
    try:
        attempt_id = quota_reserve(chosen_provider)
    except ProviderError as error:
        reason = error.reason if error.reason else "quota_unavailable"
        return {**response, "reason": reason, "message": str(error)}
    if consult is None:
        if ledger is None:
            raise ValueError("Inyecta consult o un ledger para escalar el desvío.")
        consult = _router_consult(ledger, chosen_provider)

    session.escalations += 1
    response.update(escalated=True, reason="escalated", provider=chosen_provider,
                    session_escalations=session.escalations)
    try:
        result = consult(text, max_tokens=CONSULT_MAX_TOKENS)
    except ProviderError as error:
        if ledger is not None and quota_reserve is not None:
            ledger.finish(attempt_id, None)
        # The escalation was consumed: it was reserved and attempted, so it stays counted.
        return {**response, "escalated": False, "reason": "consult_failed",
                "message": str(error), "external_requests": 1}

    advice, reply_provider, model, input_tokens, output_tokens = _reply_fields(result)
    if ledger is not None:
        ledger.finish(attempt_id, Reply(advice, input_tokens, output_tokens) if advice else None)
    if advice is None:
        # The call happened (and costs quota), so it stays counted in the session budget. It is
        # reported as a failure instead of a silent success.
        return {**response, "escalated": False, "reason": "consult_failed",
                "message": "El proveedor no devolvió consejo utilizable.", "external_requests": 1}
    return {
        **response,
        "provider": reply_provider or chosen_provider,
        "model": model,
        "advice": advice,
        "external_requests": 1,
    }
