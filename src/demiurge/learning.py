"""Project-scoped online learning from paired, observed workflow tests."""

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from sqlite3 import Connection
from typing import Literal

Outcome = Literal["passed", "failed"]
MemoryOperation = Literal["status", "pause", "resume"]

ISOLATE = "Reproduce el fallo en un caso mínimo y varía una sola condición."
CHECKLIST = "Anota la entrada, la acción y el resultado observable. Comprueba cada uno en ese orden."
STRATEGIES = {
    "isolate": ISOLATE,
    "checklist": CHECKLIST,
    "isolate_checklist": f"{ISOLATE} {CHECKLIST}",
}
RATES = (0.25, 0.75)
BATCH_SIZE = 3


@dataclass(frozen=True)
class Comparison:
    strategy: str
    attempts: int
    baseline_outcome: Outcome
    baseline_attempts: int


@dataclass(frozen=True)
class Observation:
    project: str
    context: str
    strategy: str
    reward: int
    regression: bool
    planned_ns: int


@dataclass(frozen=True)
class Hypothesis:
    claim: str
    method: str
    test: str
    falsifier: str
    parent: str | None = None


def observation(project: str, context: str, outcome: Outcome, comparison: Comparison, planned_ns: int = 0) -> Observation:
    if outcome not in ("passed", "failed") or comparison.baseline_outcome not in ("passed", "failed"):
        raise ValueError("Registra si pasó o falló cada comprobación.")
    if any(type(n) is not int or not 1 <= n <= 50 for n in (comparison.attempts, comparison.baseline_attempts)):
        raise ValueError("Registra entre 1 y 50 intentos observados por estrategia.")
    passed, baseline_passed = outcome == "passed", comparison.baseline_outcome == "passed"
    actual = (passed, -comparison.attempts if passed else 0)
    baseline = (baseline_passed, -comparison.baseline_attempts if baseline_passed else 0)
    return Observation(project, context, comparison.strategy, (actual > baseline) - (actual < baseline),
                       baseline_passed and not passed, planned_ns)


def is_paused(db: Connection, project: str) -> bool:
    return db.execute("SELECT 1 FROM paused_learning WHERE project=?", (project,)).fetchone() is not None


def hypotheses(db: Connection, project: str, context: str) -> dict:
    return {key: json.loads(payload) for key, payload in db.execute("""
        SELECT idea, payload FROM learning_hypotheses WHERE project=? AND context=? ORDER BY idea
    """, (project, context))}


def propose_hypothesis(db: Connection, project: str, context: str, idea: Hypothesis) -> dict:
    db.execute("BEGIN IMMEDIATE")
    if is_paused(db, project):
        return {"status": "paused", "project": project, "context": context, "external_requests": 0}
    current = hypotheses(db, project, context)
    if idea.parent is not None and idea.parent not in current and idea.parent not in STRATEGIES:
        raise ValueError("La idea de origen debe pertenecer al mismo contexto.")
    # The method identifies the candidate. Renaming or rewording its claim cannot create a fresh trial.
    method = " ".join(idea.method.casefold().split())
    key = "idea-" + hashlib.sha256(method.encode()).hexdigest()[:24]
    if key not in current:
        db.execute("INSERT INTO learning_hypotheses VALUES (?, ?, ?, ?)",
                   (project, context, key, json.dumps({**asdict(idea), "created_ns": time.time_ns()}, ensure_ascii=False)))
    return {"idea": key, **recommendation(db, project, context)}


def record(db: Connection, workflow: str, event: Observation) -> None:
    if event.strategy not in STRATEGIES:
        row = db.execute("SELECT payload FROM learning_hypotheses WHERE project=? AND context=? AND idea=?",
                         (event.project, event.context, event.strategy)).fetchone()
        if row is None:
            raise ValueError("Registra la hipótesis en este proyecto y contexto antes de compararla.")
        if event.planned_ns <= json.loads(row[0])["created_ns"]:
            raise ValueError("Contrasta la hipótesis en un flujo planificado después de formularla.")
    if is_paused(db, event.project):
        return
    identity = (event.project, event.context, event.strategy, workflow)
    values = (event.reward, int(event.regression))
    previous = db.execute("""
        SELECT reward, regression FROM learning_observations
        WHERE project=? AND context=? AND strategy=? AND workflow=?
    """, identity).fetchone()
    if previous == values:
        return
    # A correction replaces the earlier outcome and enters the replay at its actual time.
    db.execute("""
        INSERT OR REPLACE INTO learning_observations
            (project, context, strategy, workflow, reward, regression) VALUES (?, ?, ?, ?, ?, ?)
    """, (*identity, *values))


def fit(rows: list[tuple[int, int]]) -> dict[str, object]:
    """Two online predictors, a slower learner of plasticity, and prospective consolidation."""
    predictions = [0.0, 0.0]
    losses = [0.0, 0.0]
    batch: list[int] = []
    active, retired = False, False
    stable, negative_run = 0.0, 0
    rate_index = 0
    for index, (reward, regression) in enumerate(rows, 1):
        # Score predictions before learning from this case. Every two cases, select
        # the update rate that has forecast the observed rewards with lower error.
        for i, rate in enumerate(RATES):
            error = reward - predictions[i]
            losses[i] += 0.25 * (error * error - losses[i])
            predictions[i] += rate * error
        if index % 2 == 0:
            rate_index = int(losses[1] < losses[0])

        negative_run = negative_run + 1 if reward < 0 else 0
        if regression or negative_run >= 2:
            active, retired = False, True
            stable = 0.0
            batch.clear()
            continue

        # The candidate is formed on the first two distinct workflows in a batch.
        # Its third workflow is evaluated prospectively, never used to form that candidate.
        if len(batch) == BATCH_SIZE - 1:
            if all(value > 0 for value in batch) and reward > 0:
                active, retired = True, False
            if active:
                stable += 0.25 * ((sum(batch) + reward) / BATCH_SIZE - stable)
            batch.clear()
        else:
            batch.append(reward)

    return {"cases": len(rows), "status": "active" if active else "retired" if retired else "learning",
            "recent": round(predictions[rate_index], 4), "consolidated": round(stable, 4),
            "update_rate": RATES[rate_index], "regressions": sum(row[1] for row in rows)}


def recommendation(db: Connection, project: str, context: str) -> dict[str, object]:
    result: dict[str, object] = {"project": project, "context": context, "external_requests": 0}
    if is_paused(db, project):
        return {**result, "status": "paused"}
    ideas = hypotheses(db, project, context)
    methods = {**STRATEGIES, **{key: value["method"] for key, value in ideas.items()}}
    history = {strategy: [] for strategy in methods}
    for strategy, reward, regression in db.execute("""
        SELECT strategy, reward, regression FROM learning_observations
        WHERE project=? AND context=? ORDER BY id
    """, (project, context)):
        if strategy in history:
            history[strategy].append((reward, regression))
    models = {strategy: fit(rows) for strategy, rows in history.items()}
    if ideas:
        result["hypotheses"] = {key: {field: value for field, value in idea.items() if field != "created_ns"}
                                for key, idea in ideas.items()}
    active = [strategy for strategy, model in models.items() if model["status"] == "active"]
    if active:
        strategy = max(active, key=lambda key: 0.7 * models[key]["consolidated"] + 0.3 * models[key]["recent"])
        return {**result, "status": "adapted", "strategy": strategy, "models": models,
                "step": f"{methods[strategy]} Después ejecuta todas las comprobaciones originales."}
    available = [strategy for strategy in methods if models[strategy]["status"] != "retired"]
    result.update(status="baseline", models=models, trial_options=methods)
    if available:
        trial = max(available, key=lambda key: (models[key]["recent"], -models[key]["cases"], key in ideas))
        result["next_trial"] = {"strategy": trial, "step": methods[trial]}
    return result


def learning_trace(db: Connection, project: str, context: str, strategy: str | None = None,
                   limit: int = 20) -> dict[str, object]:
    """Explain a project-scoped strategy using workflow IDs, without copying user evidence."""
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("El límite de observaciones debe estar entre 1 y 50.")
    ideas = hypotheses(db, project, context)
    methods = {**STRATEGIES, **{key: value["method"] for key, value in ideas.items()}}
    if strategy is not None and strategy not in methods:
        raise ValueError("La estrategia no existe en este proyecto y contexto.")
    selected = [strategy] if strategy else list(methods)
    items = []
    for selected_strategy in selected:
        rows = db.execute("""
            SELECT workflow, reward, regression FROM learning_observations
            WHERE project=? AND context=? AND strategy=? ORDER BY id DESC LIMIT ?
        """, (project, context, selected_strategy, limit)).fetchall()
        total = db.execute("""
            SELECT COUNT(*) FROM learning_observations
            WHERE project=? AND context=? AND strategy=?
        """, (project, context, selected_strategy)).fetchone()[0]
        if not total and selected_strategy not in ideas:
            continue
        item: dict[str, object] = {
            "strategy": selected_strategy,
            "kind": "hypothesis" if selected_strategy in ideas else "built_in",
            "observations_total": total,
            "observations": [
                {"workflow": workflow, "reward": reward, "regression": bool(regression)}
                for workflow, reward, regression in rows
            ],
        }
        if selected_strategy in ideas:
            item["hypothesis"] = {key: value for key, value in ideas[selected_strategy].items()
                                  if key != "created_ns"}
        items.append(item)
    return {"project": project, "context": context, "strategies": items,
            "evidence_content_included": False, "external_requests": 0}


def manage_memory(db: Connection, project: str, operation: MemoryOperation, context: str | None) -> dict:
    if operation == "pause":
        db.execute("INSERT OR IGNORE INTO paused_learning (project) VALUES (?)", (project,))
    elif operation == "resume":
        db.execute("DELETE FROM paused_learning WHERE project=?", (project,))
    if context is not None:
        return recommendation(db, project, context)
    return {"project": project, "status": "paused" if is_paused(db, project) else "enabled",
            "contexts": [row[0] for row in db.execute("""
                SELECT context FROM learning_observations WHERE project=?
                UNION SELECT context FROM learning_hypotheses WHERE project=?
                UNION SELECT context FROM discovery_tracks WHERE project=?
                UNION SELECT context FROM cognitive_states WHERE project=? ORDER BY context
            """, (project, project, project, project))], "external_requests": 0}
