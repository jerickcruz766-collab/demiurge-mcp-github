"""Self-improvement loop: proposer -> executor -> deterministic gate (spec 002, P1).

The loop never deploys a candidate the gate rejected. The proposer is symbolic by default (pure
stdlib, no network): it mutates a JSON artifact using the verbatim failures left by the gate, as
LDV-RSI requires. A local model (Ollama/llama.cpp) can be injected later without changing the
contract.

Invariants:
- The gate is `acceptance.accept`, a frozen pure function; it never sees a candidate it already
  judged as deployed and always scores against holdout cases the proposer did not see.
- Each cycle spends one mutation from the project budget (8 per generation, 3 generations/day).
- Ledger rows are the audit trail: artifact, gate verdict and state.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from .acceptance import Verdict, accept
from .fixtures import Evaluation, Fixture, evaluate_candidate

BUDGET_MUTATIONS = 8
BUDGET_GENERATIONS = 3


@dataclass(frozen=True)
class Artifact:
    """A versioned candidate: immutable payload plus the digest of where it came from."""

    kind: str
    payload: dict
    parent: str | None = None

    def digest(self) -> str:
        body = json.dumps(self.payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(f"{self.kind}:{body}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CycleResult:
    """Outcome of one proposer -> executor -> gate cycle, safe to log and return over MCP."""

    accepted: bool
    reason: str
    candidate_digest: str
    parent_digest: str | None
    score: float
    baseline: dict[str, list[float]]
    candidate: dict[str, list[float]]
    evidence: tuple[dict, ...]
    mutations_left: int
    generation: int

    def as_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "candidate_digest": self.candidate_digest,
            "parent_digest": self.parent_digest,
            "score": round(float(self.score), 6),
            "baseline": self.baseline,
            "candidate": self.candidate,
            "evidence": list(self.evidence),
            "mutations_left": self.mutations_left,
            "generation": self.generation,
        }


Mutation = Callable[[Artifact, Sequence[dict]], dict]


def _anchor_for(fixture: Fixture) -> float:
    """Start anchor: the mean observed baseline score of the fixture's cases (TAME)."""
    scores = [float(case.observed) for case in fixture.cases]
    return sum(scores) / len(scores) if scores else 0.0


def _verbatim_failures(evaluation: Evaluation) -> list[dict]:
    """Failures with the observed and expected values, which the proposer must see literally."""
    return [
        {"case": case.name, "expected": case.expected, "observed": case.observed,
         "score": case.score, "evidence": case.evidence}
        for case in evaluation.cases
        if case.score < 1.0
    ]


def mutate_payload(artifact: Artifact, failures: Sequence[dict]) -> dict:
    """Symbolic proposer: make small, bounded edits driven by the verbatim failures.

    Only three artifact kinds are supported. The proposer never sees the holdout cases; it only
    sees the failures of the previous evaluation (a public brief, like LDV-RSI).
    """
    payload = dict(artifact.payload)
    if len(failures) > 3:
        failures = list(failures)[:3]
    if artifact.kind == "compaction_prompt":
        prompt = str(payload.get("prompt", "")).strip()
        if not prompt:
            prompt = "Resume la tarea en tres frases."
        # Add at most one missing constraint per failure, capped by the brief.
        existing = set(payload.get("constraints", []))
        for failure in failures:
            hint = str(failure.get("evidence", "")).strip()
            if hint and hint not in existing:
                existing.add(hint)
        payload["prompt"] = prompt
        payload["constraints"] = sorted(existing)[:6]
    elif artifact.kind == "diagnostic_policy":
        order = list(payload.get("order", []))
        for failure in failures:
            name = str(failure.get("case", ""))
            if name and name in order:
                order.remove(name)
                order.insert(0, name)
        payload["order"] = order
    elif artifact.kind == "verification_strategy":
        checks = list(payload.get("checks", []))
        for failure in failures:
            text = str(failure.get("evidence", "")).strip()
            if text and text not in checks:
                checks.append(text)
        payload["checks"] = checks[:8]
    else:
        raise ValueError(f"Tipo de artefacto desconocido: {artifact.kind}.")
    return payload


def run_cycle(
    ledger: Any,
    project: str,
    fixture: Fixture,
    artifact: Artifact,
    *,
    proposer: Mutation = mutate_payload,
    gate: Callable[..., Verdict] = accept,
    budget_mutations: int = BUDGET_MUTATIONS,
    budget_generations: int = BUDGET_GENERATIONS,
) -> CycleResult:
    """Run one proposer -> executor -> gate cycle and persist the audit rows.

    `ledger` must expose `self_improve_budget`, `spend_self_improve_mutation`,
    `save_self_improve_artifact` and `record_self_improve_gate` (the real Ledger does).
    """
    budget = ledger.self_improve_budget(
        project, mutations_per_generation=budget_mutations,
        generations_per_day=budget_generations,
    )
    if not budget["can_mutate"]:
        raise ValueError("Presupuesto de mutaciones agotado para hoy. Espera la siguiente generación.")

    baseline_payload = artifact.payload
    baseline_eval = evaluate_candidate(baseline_payload, fixture)
    failures = _verbatim_failures(baseline_eval)

    candidate_payload = proposer(artifact, failures)
    candidate = Artifact(artifact.kind, candidate_payload, artifact.digest())
    candidate_eval = evaluate_candidate(candidate.payload, fixture)

    verdict = gate(
        {candidate_eval.category: candidate_eval.scores[candidate_eval.category]},
        {baseline_eval.category: baseline_eval.scores[baseline_eval.category]},
        anchor={candidate_eval.category: _anchor_for(fixture)},
    )

    ledger.save_self_improve_artifact(project, artifact.kind, candidate.digest(),
                                      candidate.payload, artifact.digest())
    ledger.record_self_improve_gate(project, artifact.kind, candidate.digest(),
                                    artifact.digest(), verdict.accepted, verdict.reason,
                                    verdict.as_dict())
    spent = ledger.spend_self_improve_mutation(
        project, mutations_per_generation=budget_mutations,
        generations_per_day=budget_generations,
    )
    return CycleResult(
        accepted=verdict.accepted,
        reason=verdict.reason,
        candidate_digest=candidate.digest(),
        parent_digest=artifact.digest(),
        score=candidate_eval.score,
        baseline=baseline_eval.scores,
        candidate=candidate_eval.scores,
        evidence=tuple(case.as_dict() for case in candidate_eval.cases),
        mutations_left=spent["mutations_per_generation"] - spent["mutations"],
        generation=spent["generation"],
    )
