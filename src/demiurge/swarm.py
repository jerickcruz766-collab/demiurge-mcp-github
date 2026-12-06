"""Swarm neuronal: tablero compartido, neuronas y verificador inhibidor (spec 003, P0).

El swarm modela un patrón de coordinación multiagente como una red de neuronas locales:

- Cada worker es una ``Neuron`` con activación en [0, 1], umbral, peso por rol y un turno
  refractario. No usa aleatorio, reloj ni ML: dos ejecuciones con los mismos mensajes producen el
  mismo estado y el mismo digest.
- El tablero es un ``Board`` persistido en SQLite; sobrevive al cierre del chat y se reconstruye
  bit a bit desde otro proceso.
- El verificador es una neurona inhibidora: envuelve el gate determinista ``acceptance.accept``
  (fixtures holdout). Ningún voto ni mayoría puede revertir un rechazo del gate.

Este módulo es el modelo y la aritmética; la persistencia vive en ``ledger.py`` y las tools MCP en
``mcp_server.py``.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Literal

SWARM_VERSION = 1
DECAY = 0.20
EMIT_FACTOR = 0.50
INHIBIT_FACTOR = 0.50
DISPATCH_THRESHOLD = 0.60
PROBE_THRESHOLD = 0.30
NEURON_THRESHOLD = 0.50
MAX_DISPATCH = 3
MAX_TURNS = 32
DEFAULT_BUDGET_TURNS = 8
MAX_NEURONS = 32
STAGNATION_EPSILON = 0.001
SWARM_ENV = "DEMIURGE_SWARM_ON"
MAX_ESCALATIONS = 3

Decision = Literal["dispatch", "probe", "stop"]
StopReason = Literal["open", "budget", "no_new_signals", "gate_accepted", "gate_rejected", "quota"]

# Pesos por rol: el verificador pesa más (inhibe), el monitor menos (vigila).
ROLE_WEIGHTS = {
    "coordinator": 1.0,
    "verifier": 1.5,
    "monitor": 0.5,
    "worker": 1.0,
}
RESERVED_ROLES = ("coordinator", "verifier", "monitor")

RESERVED_NAMES = ("coordinador", "verificador", "monitor")


def clip(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def sigmoid(value: float) -> float:
    """Stable logistic sigmoid without overflow."""
    if value >= 0:
        z = 2.718281828459045 ** -value
        return 1.0 / (1.0 + z)
    z = 2.718281828459045 ** value
    return z / (1.0 + z)


@dataclass
class Neuron:
    """A worker neuron with deterministic activation and a refractory turn."""

    name: str
    role: str = "worker"
    activation: float = 0.0
    weight: float = 1.0
    threshold: float = NEURON_THRESHOLD
    refractory: int = 0

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Cada neurona necesita un nombre.")
        if self.name != self.name.strip() or any(c.isspace() for c in self.name):
            raise ValueError("El nombre de la neurona no puede contener espacios.")
        if self.role not in ROLE_WEIGHTS:
            raise ValueError(f"Rol de neurona desconocido: {self.role}.")
        if not 0.0 <= float(self.activation) <= 1.0:
            raise ValueError("La activación debe estar entre 0 y 1.")
        if not 0.0 < float(self.weight) <= 10.0:
            raise ValueError("El peso debe estar entre 0 y 10.")
        if not 0.0 < float(self.threshold) <= 1.0:
            raise ValueError("El umbral debe estar entre 0 y 1.")
        if type(self.refractory) is not int or self.refractory < 0:
            raise ValueError("El refractario debe ser un entero no negativo.")
        self.activation = float(self.activation)
        self.weight = float(self.weight)
        self.threshold = float(self.threshold)

    def stimulate(self, stimulus: float) -> None:
        """Apply a stimulus with the deterministic decay: a <- clip((1-λ)·a + s)."""
        if not isinstance(stimulus, (int, float)):
            raise ValueError("El estímulo debe ser un número.")
        self.activation = clip((1.0 - DECAY) * self.activation + float(stimulus))

    def fire(self) -> bool:
        """Emit if active enough, not refractory, then halve and cool down one turn."""
        if self.refractory > 0:
            self.refractory -= 1
            return False
        if self.activation < self.threshold:
            return False
        self.activation = clip(self.activation * EMIT_FACTOR)
        self.refractory = 1
        return True

    def inhibit(self) -> None:
        """The verifier veto: full activation and halve every worker."""
        self.activation = 1.0
        self.refractory = 1

    def dampen(self) -> None:
        self.activation = clip(self.activation * INHIBIT_FACTOR)

    def as_dict(self) -> dict:
        return {"name": self.name, "role": self.role, "activation": round(self.activation, 6),
                "weight": self.weight, "threshold": self.threshold, "refractory": self.refractory}


@dataclass
class Board:
    """The shared board: goal, neurons, message log and lifecycle.

    The board is a deterministic state machine: every turn scores the emitting workers, then
    dispatches, probes or confirms a stop. It never calls a provider by itself.
    """

    goal: str
    workers: tuple[str, ...]
    budget_turns: int = DEFAULT_BUDGET_TURNS
    turns: int = 0
    status: str = "open"
    stop_reason: str = "open"
    messages: list[dict] = field(default_factory=list)
    neurons: dict[str, Neuron] = field(default_factory=dict)
    last_score: float | None = None
    gate_verdict: str = ""
    escalations: int = 0
    version: int = SWARM_VERSION

    def __post_init__(self) -> None:
        if not self.goal or not self.goal.strip():
            raise ValueError("El tablero necesita un objetivo.")
        if len(self.goal) > 4000:
            raise ValueError("El objetivo no puede superar 4000 caracteres.")
        if not self.workers:
            raise ValueError("El tablero necesita al menos un worker.")
        if len(self.workers) > MAX_NEURONS:
            raise ValueError(f"El tablero admite como máximo {MAX_NEURONS} workers.")
        if len(set(self.workers)) != len(self.workers):
            raise ValueError("Los workers deben tener nombres distintos.")
        if any(name in RESERVED_NAMES for name in self.workers):
            raise ValueError("Los workers no pueden usar los nombres reservados del coordinador, el verificador o el monitor.")
        if type(self.budget_turns) is not int or not 1 <= self.budget_turns <= MAX_TURNS:
            raise ValueError(f"El presupuesto de turnos debe estar entre 1 y {MAX_TURNS}.")
        self.goal = self.goal.strip()
        self.workers = tuple(self.workers)
        if not self.neurons:
            self.neurons = {
                "coordinador": Neuron("coordinador", "coordinator", weight=ROLE_WEIGHTS["coordinator"]),
                "verificador": Neuron("verificador", "verifier", weight=ROLE_WEIGHTS["verifier"]),
                "monitor": Neuron("monitor", "monitor", weight=ROLE_WEIGHTS["monitor"]),
                **{name: Neuron(name, "worker", weight=ROLE_WEIGHTS["worker"]) for name in self.workers},
            }

    # -- lifecycle ---------------------------------------------------------

    def post(self, sender: str, recipient: str, kind: str, payload: dict) -> dict:
        if self.status != "open":
            raise ValueError("El tablero está detenido; no admite mensajes nuevos.")
        if sender not in self.neurons:
            raise ValueError(f"La neurona '{sender}' no existe en el tablero.")
        if recipient not in self.neurons:
            raise ValueError(f"La neurona '{recipient}' no existe en el tablero.")
        if not kind or len(kind) > 64:
            raise ValueError("El tipo de mensaje debe tener entre 1 y 64 caracteres.")
        message = {"seq": len(self.messages) + 1, "sender": sender, "recipient": recipient,
                   "kind": kind, "payload": payload, "digest": _digest(payload)}
        self.messages.append(message)
        if recipient != sender:
            self.neurons[recipient].stimulate(1.0 if kind == "brief" else 0.5)
        return message

    def decide(self) -> dict:
        """Score the emitting workers and choose dispatch/probe/stop deterministically."""
        # Score is computed from the activation BEFORE firing, so a hot board dispatches instead of
        # being halved into a false "probe". Only the dispatched neurons then fire.
        ready = [self.neurons[name] for name in sorted(self.workers)
                 if self.neurons[name].refractory == 0 and self.neurons[name].activation >= self.neurons[name].threshold]
        denominator = sum(neuron.weight for neuron in ready)
        score = (sum(neuron.weight * neuron.activation for neuron in ready) / denominator
                 if denominator else 0.0)
        decision: Decision = ("dispatch" if score >= DISPATCH_THRESHOLD else
                              "probe" if score >= PROBE_THRESHOLD else "stop")
        if decision == "dispatch":
            dispatched = tuple(neuron.name for neuron in ready[:MAX_DISPATCH])
            for name in dispatched:
                self.neurons[name].fire()
        else:
            dispatched = ()
            for name in sorted(self.workers):
                self.neurons[name].fire()  # apply refractory/decay even when not dispatched
        if decision == "stop":
            self.stop("no_new_signals")
        self.last_score = round(score, 6)
        return {"decision": decision, "score": round(score, 6),
                "dispatched": list(dispatched), "external_requests": 0}

    def stop(self, reason: StopReason) -> None:
        if self.status != "open":
            return
        self.status = {"budget": "stopped", "no_new_signals": "stopped", "quota": "stopped",
                       "gate_accepted": "accepted", "gate_rejected": "rejected"}.get(reason, "stopped")
        self.stop_reason = reason

    # -- coordination ------------------------------------------------------

    def step(self) -> dict:
        """Run one deterministic turn with explicit stop reasons, in priority order."""
        if self.status != "open":
            raise ValueError("El tablero está detenido; no admite más pasos.")
        if self.turns >= self.budget_turns:
            self.stop("budget")
            return {"turn": self.turns, "decision": "stop", "score": self.last_score or 0.0,
                    "dispatched": [], "stop_reason": "budget", "external_requests": 0}
        self.turns += 1
        result = self.decide()
        if (self.last_score is not None and result["score"] == self.last_score
                and result["decision"] == "stop"):
            self.stop("no_new_signals")
            result["stop_reason"] = "no_new_signals"
        else:
            result["stop_reason"] = self.stop_reason
        return {"turn": self.turns, **result}

    def verify(self, fixture, candidate, *, accept, evaluate, baseline=None) -> dict:
        """Inhibitory neuron: only the deterministic gate can accept a signal.

        `accept`, `evaluate` and the baseline scores are injected (usually
        ``acceptance.accept``, ``fixtures.evaluate_candidate`` and the base scores) so the core
        stays dependency-free and testable. The candidate is compared against the *baseline*
        holdout scores, never against itself.
        """
        evaluation = evaluate(candidate, fixture)
        candidate_scores = {evaluation.category: evaluation.scores[evaluation.category]}
        if baseline is None:
            raise ValueError("El verificador necesita las puntuaciones base del holdout.")
        verdict = accept(
            candidate_scores,
            {evaluation.category: list(baseline)},
            anchor={evaluation.category: _anchor(evaluation)},
        )
        if verdict.accepted:
            self.gate_verdict = "accepted"
            self.stop("gate_accepted")
            return {"accepted": True, "reason": verdict.reason, "score": evaluation.score}
        if verdict.reason == "insufficient_evidence":
            self.gate_verdict = "insufficient_evidence"
            return {"accepted": False, "reason": verdict.reason, "score": evaluation.score}
        self.gate_verdict = "rejected"
        self.neurons["verificador"].inhibit()
        for name in self.workers:
            self.neurons[name].dampen()
        self.stop("gate_rejected")
        return {"accepted": False, "reason": verdict.reason, "score": evaluation.score}

    def escalate(self, *, authorized_goal: str, prompt: str, consult,
                 provider: str, environ: dict | None = None) -> dict:
        """Bounded, opt-in escalation to a provider; the swarm never calls by default.

        Requires ``DEMIURGE_SWARM_ON=1`` and an explicit ``authorized_goal`` matching the board
        goal. The caller injects ``consult`` (already wrapped with the ledger reservation) so the
        core stays network-free and testable. At most ``MAX_ESCALATIONS`` per board.
        """
        variables = os.environ if environ is None else environ
        if variables.get(SWARM_ENV) != "1":
            return {"escalated": False, "reason": "disabled", "external_requests": 0}
        if not authorized_goal or authorized_goal.strip() != self.goal:
            return {"escalated": False, "reason": "not_authorized", "external_requests": 0}
        if self.status != "open":
            return {"escalated": False, "reason": "stopped", "external_requests": 0}
        if self.escalations >= MAX_ESCALATIONS:
            return {"escalated": False, "reason": "quota", "external_requests": 0}
        if not prompt.strip() or len(prompt) > 4000:
            raise ValueError("La consulta de escalado debe tener entre 1 y 4000 caracteres.")
        self.escalations += 1
        try:
            advice = consult(prompt, max_tokens=512, provider=provider)
        except ValueError as error:
            return {"escalated": False, "reason": "quota", "message": str(error),
                    "external_requests": 1}
        except Exception as error:  # provider failures must not crash the board
            return {"escalated": False, "reason": "consult_failed", "message": str(error),
                    "external_requests": 1}
        return {"escalated": True, "reason": "escalated", "advice": str(advice)[:1200],
                "provider": provider, "external_requests": 1,
                "escalations": self.escalations, "max_escalations": MAX_ESCALATIONS}

    def digest(self) -> str:
        return _digest(self.as_dict())

    def as_dict(self) -> dict:
        return {
            "version": self.version, "goal": self.goal, "workers": list(self.workers),
            "budget_turns": self.budget_turns, "turns": self.turns, "status": self.status,
            "stop_reason": self.stop_reason, "last_score": self.last_score,
            "gate_verdict": self.gate_verdict, "escalations": self.escalations,
            "neurons": {name: neuron.as_dict() for name, neuron in sorted(self.neurons.items())},
            "messages": list(self.messages),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Board":
        board = cls(goal=data["goal"], workers=tuple(data["workers"]),
                    budget_turns=data["budget_turns"], turns=data.get("turns", 0),
                    status=data.get("status", "open"), stop_reason=data.get("stop_reason", "open"),
                    messages=[dict(message) for message in data.get("messages", [])],
                    last_score=data.get("last_score"),
                    gate_verdict=data.get("gate_verdict", ""),
                    escalations=data.get("escalations", 0),
                    version=data.get("version", SWARM_VERSION))
        for name, payload in data.get("neurons", {}).items():
            board.neurons[name] = Neuron(**payload)
        return board


def _digest(payload: object) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _anchor(evaluation) -> float:
    """Start anchor for the gate: the mean expected score of the holdout fixture."""
    scores = [float(case.expected) for case in evaluation.cases]
    return sum(scores) / len(scores) if scores else 0.0


def board_id(goal: str, workers: tuple[str, ...]) -> str:
    return hashlib.sha256(json.dumps([goal, list(workers)], ensure_ascii=False).encode()).hexdigest()[:24]
