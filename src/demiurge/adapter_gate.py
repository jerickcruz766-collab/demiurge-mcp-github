"""Gate determinista para adaptadores IA³ sobre casos holdout (spec 002, T110).

El adaptador solo se despliega si ``acceptance.accept`` lo acepta contra las puntuaciones base en
casos holdout que el entrenamiento no vio. El gate es la misma función pura TAME + permutación
emparejada del bucle de auto-mejora: aquí no hay LLM que juzgue ni umbral propio.

Puntuación de un par: el adaptador reescala las activaciones de cada capa y un readout fijo del
modelo base (que el adaptador **no** aprende) produce una probabilidad. La puntuación del caso es
el Brier score ``1 - (probabilidad - target)^2``, acotado a [0, 1] y monótono en la probabilidad:
acercarse al target siempre mejora, sin premiar la incertidumbre.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .acceptance import DEFAULT_MIN_CASES, DEFAULT_PERMUTATIONS, DEFAULT_SEED, Verdict, accept
from .adapters import IA3Adapter, _is_number, _numpy, _vector

DEFAULT_CATEGORY = "holdout"
DEFAULT_READOUT = 1.0
# El logit se recorta antes de la sigmoide para que exp() nunca desborde.
LOGIT_CLIP = 60.0


@dataclass(frozen=True)
class AdapterAssessment:
    """Veredicto del gate con las puntuaciones que lo produjeron, listo para auditar."""

    accepted: bool
    reason: str
    verdict: Verdict
    baseline: dict[str, list[float]]
    candidate: dict[str, list[float]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "verdict": self.verdict.as_dict(),
            "baseline": self.baseline,
            "candidate": self.candidate,
        }


def _holdout_pairs(
    pairs: Sequence[Mapping[str, Any]],
    layers: Mapping[str, int] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Valida y agrupa los pares holdout por categoría.

    Con ``layers`` (nombre → tamaño esperado) exige que cada par cubra exactamente esas capas con
    sus tamaños; sin ``layers`` acepta cualquier mapa de capas no vacío (para puntuar la base).
    """
    if isinstance(pairs, (str, bytes)) or not isinstance(pairs, Sequence) or not pairs:
        raise ValueError("El gate necesita al menos un par holdout.")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for index, pair in enumerate(pairs, start=1):
        if not isinstance(pair, Mapping):
            raise ValueError(f"El par holdout {index} debe ser un mapa.")
        category = pair.get("category", DEFAULT_CATEGORY)
        if not isinstance(category, str) or not category.strip():
            raise ValueError(f"La categoría del par holdout {index} debe ser un texto no vacío.")
        raw_activations = pair.get("activations")
        if not isinstance(raw_activations, Mapping) or not raw_activations:
            raise ValueError(f"Las activaciones del par holdout {index} deben ser un mapa no vacío.")
        if layers is not None and set(raw_activations) != set(layers):
            raise ValueError(
                f"Las activaciones del par holdout {index} deben cubrir exactamente las capas "
                "del adaptador."
            )
        activations = {
            name: _vector(raw_activations[name], f"La capa '{name}' del par holdout {index}")
            for name in raw_activations
        }
        if layers is not None:
            for name, values in activations.items():
                if len(values) != layers[name]:
                    raise ValueError(
                        f"La capa '{name}' del par holdout {index} tiene {len(values)} valores y "
                        f"el adaptador espera {layers[name]}."
                    )
        if "target" not in pair:
            raise ValueError(f"El par holdout {index} necesita 'target' entre 0 y 1.")
        target = pair["target"]
        if not _is_number(target) or not math.isfinite(float(target)) or not 0.0 <= float(target) <= 1.0:
            raise ValueError(f"El target del par holdout {index} debe estar entre 0 y 1.")
        raw_readout = pair.get("readout")
        if raw_readout is None:
            readout = {name: [DEFAULT_READOUT] * len(values) for name, values in activations.items()}
        else:
            if not isinstance(raw_readout, Mapping) or set(raw_readout) != set(activations):
                raise ValueError(
                    f"El readout del par holdout {index} debe cubrir exactamente sus capas."
                )
            readout = {}
            for name, values in activations.items():
                vector = _vector(raw_readout[name], f"El readout de la capa '{name}' del par {index}")
                if len(vector) != len(values):
                    raise ValueError(
                        f"El readout de la capa '{name}' del par {index} no coincide con sus "
                        "activaciones."
                    )
                readout[name] = vector
        grouped.setdefault(category.strip(), []).append(
            {"activations": activations, "target": float(target), "readout": readout}
        )
    return grouped


def _score_pair(adapter: IA3Adapter, pair: Mapping[str, Any]) -> float:
    np = _numpy()
    total = 0.0
    for name in adapter.scales:
        activations = np.asarray(pair["activations"][name], dtype=float)
        readout = np.asarray(pair["readout"][name], dtype=float)
        scales = np.asarray(adapter.scales[name], dtype=float)
        total += float(np.dot(readout, activations * scales))
    total = max(-LOGIT_CLIP, min(LOGIT_CLIP, total))
    probability = 1.0 / (1.0 + math.exp(-total))
    return max(0.0, min(1.0, 1.0 - (probability - pair["target"]) ** 2))


def score_pairs(
    adapter: IA3Adapter,
    pairs: Sequence[Mapping[str, Any]],
) -> dict[str, list[float]]:
    """Puntúa cada par holdout por categoría con el modelo base más el adaptador."""
    grouped = _holdout_pairs(
        pairs, {name: len(vector) for name, vector in adapter.scales.items()}
    )
    return {
        category: [_score_pair(adapter, pair) for pair in grouped[category]]
        for category in sorted(grouped)
    }


def _identity_for(grouped: Mapping[str, list[dict[str, Any]]]) -> IA3Adapter:
    first = next(iter(grouped.values()))[0]
    return IA3Adapter(
        model_id="base",
        run_id="baseline",
        scales={name: [1.0] * len(vector) for name, vector in first["activations"].items()},
    )


def score_base(pairs: Sequence[Mapping[str, Any]]) -> dict[str, list[float]]:
    """Puntúa los mismos pares con un adaptador identidad (todas las escalas a 1.0)."""
    grouped = _holdout_pairs(pairs)
    identity = _identity_for(grouped)
    return {
        category: [_score_pair(identity, pair) for pair in grouped[category]]
        for category in sorted(grouped)
    }


def assess_adapter(
    adapter: IA3Adapter,
    holdout_pairs: Sequence[Mapping[str, Any]],
    baseline_scores: Mapping[str, Sequence[float]] | None = None,
    *,
    anchor: Mapping[str, float] | None = None,
    tolerances: Mapping[str, float] | None = None,
    min_cases: int = DEFAULT_MIN_CASES,
    permutations: int = DEFAULT_PERMUTATIONS,
    seed: int = DEFAULT_SEED,
) -> AdapterAssessment:
    """Evalúa el adaptador con ``acceptance.accept`` sobre el holdout.

    ``baseline_scores`` puede omitirse: entonces se puntúa la base identidad con los mismos pares.
    Si se pasa, debe tener una lista por categoría en el mismo orden que los pares holdout.
    """
    candidate = score_pairs(adapter, holdout_pairs)
    if baseline_scores is None:
        baseline = score_base(holdout_pairs)
    else:
        if not isinstance(baseline_scores, Mapping):
            raise ValueError("Las puntuaciones base deben ser un mapa categoría → lista.")
        for category, values in baseline_scores.items():
            if isinstance(values, (str, bytes, Mapping)) or not isinstance(values, Iterable):
                raise ValueError(
                    f"Las puntuaciones base de la categoría '{category}' deben ser una lista."
                )
            for value in values:
                if not _is_number(value) or not math.isfinite(float(value)):
                    raise ValueError(
                        f"Las puntuaciones base de la categoría '{category}' deben ser números finitos."
                    )
        baseline = {
            category: [float(value) for value in values]
            for category, values in baseline_scores.items()
        }
        if set(baseline) != set(candidate):
            raise ValueError("La base y el holdout deben cubrir las mismas categorías.")
        for category, scores in baseline.items():
            if len(scores) != len(candidate[category]):
                raise ValueError(
                    f"La categoría '{category}' necesita tantas puntuaciones base como casos holdout."
                )
    verdict = accept(
        candidate,
        baseline,
        anchor=anchor,
        tolerances=tolerances,
        min_cases=min_cases,
        permutations=permutations,
        seed=seed,
    )
    return AdapterAssessment(
        accepted=verdict.accepted,
        reason=verdict.reason,
        verdict=verdict,
        baseline=baseline,
        candidate=candidate,
    )


def accept_adapter(
    adapter: IA3Adapter,
    holdout_pairs: Sequence[Mapping[str, Any]],
    baseline_scores: Mapping[str, Sequence[float]] | None = None,
    **kwargs: Any,
) -> bool:
    """Devuelve True **solo** si el gate acepta el adaptador en holdout.

    La llamada no despliega nada: el llamador decide copiar el sidecar únicamente cuando recibe
    True. Cualquier rechazo del gate (pocos casos, no significativo, media o categoría bajo el
    margen) se traduce en False.
    """
    return assess_adapter(adapter, holdout_pairs, baseline_scores, **kwargs).accepted
