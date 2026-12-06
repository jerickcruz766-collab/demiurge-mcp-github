"""Shim IA³ ligero en NumPy puro para la fase 2 de auto-mejora (spec 002, T110).

Los pesos base **nunca** se modifican: un adaptador es solo un vector de escala por capa
(nombre → vector), inicializado a 1.0, que se guarda como sidecar JSON y se aplica en inferencia.
Seguir IA³ (EWC-IA3, 2612.04849) evita el acoplamiento cruzado de LoRA y preserva la Fisher
diagonal: escalar una activación no mezcla canales de otras tareas.

NumPy es una dependencia **opcional** (``pip install 'demiurge-mcp[adapters]'``). El módulo se
puede importar, inspeccionar, guardar y cargar sin NumPy; solo ``fit``, ``apply`` y el scoring
del gate lo necesitan. Si falta, el error indica el extra exacto que hay que instalar.

Formato de un par de entrenamiento (``fit``)::

    {"activations": {"capa": [1.0, 0.5]}, "label": 1.0}   # label ∈ {-1, 1}

Formato de un par holdout (``adapter_gate.score_pairs``)::

    {"activations": {"capa": [1.0, 0.5]}, "target": 1.0, "readout": {"capa": [1.0, 1.0]}}

``target`` es la probabilidad deseada en [0, 1] y ``readout`` un vector fijo del modelo base
(opcional; por defecto unos). El adaptador no aprende el readout: solo reescala activaciones.
"""

from __future__ import annotations

import hashlib
import json
import math
import numbers
import os
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ADAPTER_VERSION = 1
DEFAULT_STEP = 0.05
DEFAULT_PASSES = 8
DEFAULT_CLIP = 1.0
DEFAULT_EWC_LAMBDA = 0.0
MIN_SCALE = 0.1
MAX_SCALE = 10.0
# Un gradiente por debajo de este umbral se considera cero: evita que el ruido de coma flotante
# mueva canales sin señal y mantiene el resultado determinista.
GRADIENT_EPSILON = 1e-12

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

NumPy = Any


class MissingDependencyError(ImportError):
    """NumPy no está instalado; el adaptador IA³ es un extra opcional."""


def _numpy() -> NumPy:
    """Importa NumPy de forma perezosa y explica cómo instalar el extra si falta."""
    try:
        import numpy
    except ImportError:
        raise MissingDependencyError(
            "El adaptador IA³ necesita NumPy. Instala el extra opcional con "
            "pip install 'demiurge-mcp[adapters]'."
        ) from None
    return numpy


def _identifier(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise ValueError(
            f"El campo {field_name} debe ser un identificador simple "
            "(letras, números, punto, guion o guion bajo)."
        )
    return value


def _is_number(value: object) -> bool:
    """Acepta enteros y flotantes reales (incluidos los de NumPy), pero nunca booleanos."""
    return not isinstance(value, bool) and isinstance(value, numbers.Real)


def _vector(values: object, label: str) -> list[float]:
    if isinstance(values, (str, bytes, Mapping)) or not isinstance(values, Iterable):
        raise ValueError(f"{label} debe ser una secuencia de números finitos.")
    out: list[float] = []
    for value in values:
        if not _is_number(value) or not math.isfinite(float(value)):
            raise ValueError(f"{label} debe contener solo números finitos.")
        out.append(float(value))
    if not out:
        raise ValueError(f"{label} no puede estar vacío.")
    return out


def _layers_mapping(adapter: "IA3Adapter", activations: object, label: str) -> dict[str, list[float]]:
    if not isinstance(activations, Mapping):
        raise ValueError(f"{label} debe ser un mapa capa → vector de activaciones.")
    expected = set(adapter.scales)
    provided = set(activations)
    if provided != expected:
        missing = sorted(expected - provided)
        extra = sorted(provided - expected)
        detail = []
        if missing:
            detail.append(f"faltan {missing}")
        if extra:
            detail.append(f"sobran {extra}")
        raise ValueError(
            f"{label} debe cubrir exactamente las capas del adaptador ({'; '.join(detail)})."
        )
    vectors: dict[str, list[float]] = {}
    for name in adapter.scales:
        vector = _vector(activations[name], f"La capa '{name}' de {label}")
        if len(vector) != len(adapter.scales[name]):
            raise ValueError(
                f"La capa '{name}' de {label} tiene {len(vector)} valores y el adaptador "
                f"espera {len(adapter.scales[name])}."
            )
        vectors[name] = vector
    return vectors


@dataclass
class IA3Adapter:
    """Vector de escala IA³ por capa, ligado a un modelo y a una ejecución.

    ``scales`` se copia y valida al construir el adaptador. Las escalas son multiplicativas y
    positivas: 1.0 significa "sin cambio" y el clip del entrenamiento las mantiene en
    ``[MIN_SCALE, MAX_SCALE]``. Ningún método toca pesos del modelo base.
    """

    model_id: str
    run_id: str
    scales: dict[str, list[float]] = field(default_factory=dict)
    seed: int = 0
    version: int = ADAPTER_VERSION

    def __post_init__(self) -> None:
        self.model_id = _identifier(self.model_id, "model_id")
        self.run_id = _identifier(self.run_id, "run_id")
        if not isinstance(self.version, int) or isinstance(self.version, bool):
            raise ValueError("La versión del adaptador debe ser un entero.")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise ValueError("El seed del adaptador debe ser un entero.")
        if self.version != ADAPTER_VERSION:
            raise ValueError(f"Versión de adaptador no soportada: {self.version}.")
        if not isinstance(self.scales, Mapping) or not self.scales:
            raise ValueError("El adaptador necesita al menos una capa con su vector de escala.")
        normalized: dict[str, list[float]] = {}
        for raw_name, raw_vector in self.scales.items():
            name = _identifier(raw_name, "el nombre de la capa")
            vector = _vector(raw_vector, f"Las escalas de la capa '{name}'")
            if any(value <= 0.0 for value in vector):
                raise ValueError(f"Las escalas de la capa '{name}' deben ser positivas.")
            normalized[name] = vector
        self.scales = normalized

    @classmethod
    def create(
        cls,
        model_id: str,
        run_id: str,
        layers: Mapping[str, int],
        *,
        seed: int = 0,
    ) -> "IA3Adapter":
        """Crea un adaptador con cada escala inicializada a 1.0 para las capas indicadas."""
        if not isinstance(layers, Mapping) or not layers:
            raise ValueError("Hay que indicar al menos una capa con su tamaño.")
        scales: dict[str, list[float]] = {}
        for raw_name, size in layers.items():
            name = _identifier(raw_name, "el nombre de la capa")
            if not isinstance(size, int) or isinstance(size, bool) or size < 1:
                raise ValueError(f"El tamaño de la capa '{name}' debe ser un entero positivo.")
            scales[name] = [1.0] * size
        return cls(model_id=model_id, run_id=run_id, scales=scales, seed=seed)

    def copy(self) -> "IA3Adapter":
        """Copia independiente; útil para no mutar el adaptador original al entrenar."""
        return IA3Adapter(
            model_id=self.model_id,
            run_id=self.run_id,
            scales={name: list(vector) for name, vector in self.scales.items()},
            seed=self.seed,
            version=self.version,
        )


def digest(adapter: IA3Adapter) -> str:
    """SHA-256 estable de las escalas, escrito en ``meta.json`` para detectar corrupción.

    No se redondea: ``json`` escribe el ``repr`` completo del float, que en Python vuelve al mismo
    valor al cargar, así que ``digest(load(save(a))) == digest(a)`` y dos adaptadores que difieren
    en un bit no comparten digest.
    """
    payload = {
        name: [float(value) for value in vector]
        for name, vector in sorted(adapter.scales.items())
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def adapter_directory(model_id: str, run_id: str, *, home: Path | None = None) -> Path:
    """Ruta documentada del sidecar: ``~/.demiurge/adapters/<model_id>/<run_id>/``."""
    model_id = _identifier(model_id, "model_id")
    run_id = _identifier(run_id, "run_id")
    base = Path(home) if home is not None else Path(
        os.environ.get("DEMIURGE_HOME") or Path.home() / ".demiurge"
    )
    return base / "adapters" / model_id / run_id


def _training_pairs(adapter: IA3Adapter, pairs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(pairs, (str, bytes)) or not isinstance(pairs, Sequence) or not pairs:
        raise ValueError("fit necesita al menos un par de entrenamiento.")
    normalized: list[dict[str, Any]] = []
    for index, pair in enumerate(pairs, start=1):
        if not isinstance(pair, Mapping):
            raise ValueError(f"El par de entrenamiento {index} debe ser un mapa.")
        if "label" not in pair:
            raise ValueError(f"El par de entrenamiento {index} necesita 'label' (-1 o 1).")
        label = pair["label"]
        if not _is_number(label) or not math.isfinite(float(label)) or float(label) not in (-1.0, 1.0):
            raise ValueError(f"El label del par {index} debe ser -1 o 1.")
        normalized.append(
            {
                "activations": _layers_mapping(
                    adapter, pair.get("activations"), f"las activaciones del par {index}"
                ),
                "label": float(label),
            }
        )
    return normalized


def _fisher_mapping(adapter: IA3Adapter, fisher: Mapping[str, Sequence[float]] | None) -> dict[str, list[float]]:
    if fisher is None:
        return {}
    if not isinstance(fisher, Mapping):
        raise ValueError("La Fisher diagonal debe ser un mapa capa → vector.")
    out: dict[str, list[float]] = {}
    for name in adapter.scales:
        if name not in fisher:
            continue
        vector = _vector(fisher[name], f"La Fisher de la capa '{name}'")
        if len(vector) != len(adapter.scales[name]):
            raise ValueError(f"La Fisher de la capa '{name}' no coincide con su tamaño.")
        if any(value < 0.0 for value in vector):
            raise ValueError(f"La Fisher de la capa '{name}' no puede ser negativa.")
        out[name] = vector
    return out


def fit(
    adapter: IA3Adapter,
    pairs: Sequence[Mapping[str, Any]],
    *,
    step: float = DEFAULT_STEP,
    passes: int = DEFAULT_PASSES,
    clip: float = DEFAULT_CLIP,
    ewc_lambda: float = DEFAULT_EWC_LAMBDA,
    fisher: Mapping[str, Sequence[float]] | None = None,
) -> IA3Adapter:
    """Ajusta las escalas con gradiente de signo acotado y devuelve un adaptador nuevo.

    Regla: para cada capa y coordenada, ``g = mean(label * activación)``; si hay Fisher, se le
    resta ``ewc_lambda * fisher * (escala - 1)`` (penalización EWC diagonal opcional). La escala
    se multiplica por ``1 + step * sign(g)`` y se recorta a ``[MIN_SCALE, MAX_SCALE]``. El paso y
    el clip son pequeños a propósito: el shim nunca toca pesos base ni aprende un readout.
    """
    np = _numpy()
    if not _is_number(step) or not math.isfinite(float(step)) or not 0.0 < float(step) <= 1.0:
        raise ValueError("El paso de entrenamiento debe estar entre 0 y 1.")
    if not isinstance(passes, int) or isinstance(passes, bool) or passes < 1:
        raise ValueError("El número de pasadas debe ser un entero positivo.")
    if not _is_number(clip) or not math.isfinite(float(clip)) or float(clip) <= 0.0:
        raise ValueError("El clip del paso debe ser positivo.")
    if not _is_number(ewc_lambda) or not math.isfinite(float(ewc_lambda)) or float(ewc_lambda) < 0.0:
        raise ValueError("ewc_lambda no puede ser negativo.")
    normalized = _training_pairs(adapter, pairs)
    fisher_vectors = _fisher_mapping(adapter, fisher)
    if ewc_lambda and not fisher_vectors:
        raise ValueError("La penalización EWC necesita la Fisher diagonal del adaptador.")

    scales = {
        name: np.asarray(vector, dtype=float) for name, vector in adapter.scales.items()
    }
    rng = random.Random(adapter.seed)
    order = list(range(len(normalized)))
    for _ in range(passes):
        rng.shuffle(order)
        gradients = {name: np.zeros_like(values) for name, values in scales.items()}
        for index in order:
            pair = normalized[index]
            for name in scales:
                gradients[name] += pair["label"] * np.asarray(pair["activations"][name], dtype=float)
        for name in scales:
            gradient = gradients[name] / len(normalized)
            if ewc_lambda:
                fisher_vector = np.asarray(fisher_vectors[name], dtype=float)
                gradient = gradient - ewc_lambda * fisher_vector * (scales[name] - 1.0)
            gradient = np.where(np.abs(gradient) <= GRADIENT_EPSILON, 0.0, gradient)
            delta = np.clip(step * np.sign(gradient), -clip, clip)
            scales[name] = np.clip(scales[name] * (1.0 + delta), MIN_SCALE, MAX_SCALE)

    return IA3Adapter(
        model_id=adapter.model_id,
        run_id=adapter.run_id,
        scales={name: [float(value) for value in values] for name, values in scales.items()},
        seed=adapter.seed,
        version=adapter.version,
    )


def apply(
    adapter: IA3Adapter,
    activations: Mapping[str, Sequence[float]],
) -> dict[str, NumPy]:
    """Devuelve las activaciones reescaladas por capa (sin modificar la entrada)."""
    np = _numpy()
    vectors = _layers_mapping(adapter, activations, "Las activaciones")
    return {
        name: np.asarray(vectors[name], dtype=float) * np.asarray(adapter.scales[name], dtype=float)
        for name in adapter.scales
    }


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def save(
    adapter: IA3Adapter,
    directory: Path | str,
    *,
    gate: Mapping[str, Any] | None = None,
) -> Path:
    """Guarda ``adapter.json`` y ``meta.json``; devuelve el directorio del sidecar.

    ``gate`` es opcional y permite auditar el veredicto que autorizó el despliegue. El rollback
    consiste en borrar el directorio: los pesos base no se tocaron y no hay nada que reentrenar.
    """
    target = Path(directory)
    if target.exists() and not target.is_dir():
        raise ValueError(f"La ruta del sidecar no es un directorio: {target}")
    target.mkdir(parents=True, exist_ok=True)
    adapter_digest = digest(adapter)
    payload = {
        "version": adapter.version,
        "model_id": adapter.model_id,
        "run_id": adapter.run_id,
        "seed": adapter.seed,
        "digest": adapter_digest,
        "scales": {
            name: [float(value) for value in vector]
            for name, vector in sorted(adapter.scales.items())
        },
    }
    meta = {
        "version": adapter.version,
        "model_id": adapter.model_id,
        "run_id": adapter.run_id,
        "digest": adapter_digest,
        "seed": adapter.seed,
        "layers": {name: len(vector) for name, vector in sorted(adapter.scales.items())},
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if gate is not None:
        meta["gate"] = dict(gate)
    _write_json(target / "adapter.json", payload)
    _write_json(target / "meta.json", meta)
    return target


def load(directory: Path | str) -> IA3Adapter:
    """Carga y verifica un sidecar. Un digest distinto se rechaza con ``ValueError``."""
    target = Path(directory)
    meta_path = target / "meta.json"
    adapter_path = target / "adapter.json"
    if not meta_path.is_file():
        raise ValueError(f"Falta meta.json en el directorio del adaptador: {target}")
    if not adapter_path.is_file():
        raise ValueError(f"Falta adapter.json en el directorio del adaptador: {target}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        payload = json.loads(adapter_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"No se pudo leer el sidecar del adaptador: {error}") from None
    if not isinstance(meta, dict) or not isinstance(payload, dict):
        raise ValueError("El sidecar del adaptador debe contener objetos JSON.")
    if meta.get("version") != ADAPTER_VERSION:
        raise ValueError(f"Versión de adaptador no soportada: {meta.get('version')}.")
    if not isinstance(payload.get("scales"), Mapping) or not payload["scales"]:
        raise ValueError("adapter.json no contiene las escalas del adaptador.")
    if meta.get("model_id") != payload.get("model_id") or meta.get("run_id") != payload.get("run_id"):
        raise ValueError("meta.json y adapter.json no identifican el mismo modelo y ejecución.")
    adapter = IA3Adapter(
        model_id=payload.get("model_id"),
        run_id=payload.get("run_id"),
        scales=payload.get("scales"),
        seed=payload.get("seed", 0),
        version=payload.get("version", ADAPTER_VERSION),
    )
    if digest(adapter) != meta.get("digest") or meta.get("digest") != payload.get("digest"):
        raise ValueError("El digest del adaptador no coincide; el sidecar está corrupto.")
    return adapter
