"""Generate diagnostic policies and evaluate them on later observations."""

import json
from collections import Counter
from dataclasses import dataclass
from functools import cache
from sqlite3 import Connection

from .cognition import capture
from .development import work_name
from .learning import is_paused

TRAINING_CASES = 6
VALIDATION_CASES = 3
TRAINING_WINDOW = 32


@dataclass(frozen=True)
class CheckMeasurement:
    name: str
    passed: bool
    cost: int


@dataclass(frozen=True)
class CheckCase:
    name: str
    signals: list[str]
    checks: list[CheckMeasurement]
    expected_passed: bool


def signal_names(signals: list[str]) -> list[str]:
    if len(signals) > 8:
        raise ValueError("Describe hasta ocho señales que podían observarse antes del diagnóstico.")
    return sorted({work_name(signal) for signal in signals})


def measured_sample(observed: CheckCase) -> dict:
    if not 2 <= len(observed.checks) <= 8:
        raise ValueError("Mide entre dos y ocho comprobaciones independientes por caso.")
    checks = {}
    for check in observed.checks:
        name = work_name(check.name)
        if name in checks or type(check.cost) is not int or not 1 <= check.cost <= 1_000_000:
            raise ValueError("Usa nombres únicos y costes enteros de 1 a 1 000 000 en la misma unidad.")
        checks[name] = {"passed": check.passed, "cost": check.cost}
    if observed.expected_passed != all(check["passed"] for check in checks.values()):
        raise ValueError("Las mediciones no coinciden con el resultado integral del caso.")
    return {"name": work_name(observed.name), "signals": signal_names(observed.signals), "checks": checks}


def cost(order: list[str], checks: dict) -> int:
    spent = 0
    for name in order:
        check = checks[name]
        spent += check["cost"]
        if not check["passed"]:
            break
    return spent


def apply_policy(policy: dict, signals: list[str]) -> list[str]:
    if "signal" not in policy:
        return policy["order"]
    return policy["present"] if policy["signal"] in signals else policy["absent"]


def best_order(names: list[str], cases: list[dict]) -> list[str]:
    """Find the lowest measured diagnostic cost over permutations using subsets."""
    full = (1 << len(names)) - 1
    measurements = [row["checks"] for row in cases]
    masks = [sum(1 << i for i, name in enumerate(names) if checks[name]["passed"]) for checks in measurements]

    @cache
    def best(done: int) -> tuple[int, tuple[str, ...]]:
        if done == full:
            return 0, ()
        remaining_cases = [checks for mask, checks in zip(masks, measurements) if mask & done == done]
        choices = []
        for i, name in enumerate(names):
            if not done & (1 << i):
                later, sequence = best(done | (1 << i))
                current = sum(checks[name]["cost"] for checks in remaining_cases)
                choices.append((current + later, (name, *sequence)))
        return min(choices, key=lambda choice: choice[0])

    return list(best(0)[1])


def score(policy: dict, cases: list[dict]) -> int:
    return sum(cost(apply_policy(policy, row["signals"]), row["checks"]) for row in cases)


def generate(state: dict, cases: list[dict]) -> dict | None:
    baseline = state["baseline"]
    active = state["active"]
    incumbent = active["policy"] if active else {"order": baseline}
    incumbent_cost = score(incumbent, cases)
    candidates = [{"order": best_order(baseline, cases)}]
    support = Counter(value for case in cases for value in case["signals"])
    eligible = [signal for signal, count in support.items() if 2 <= count <= len(cases) - 2]
    eligible.sort(key=lambda signal: (-min(support[signal], len(cases) - support[signal]), signal))
    for signal in eligible[:16]:
        present = [case for case in cases if signal in case["signals"]]
        absent = [case for case in cases if signal not in case["signals"]]
        when_present, when_absent = best_order(baseline, present), best_order(baseline, absent)
        if when_present != when_absent:
            candidates.append({"signal": signal, "present": when_present, "absent": when_absent})
    blocked = [entry["policy"] for entry in state["archive"]
               if entry["status"] != "accepted" and state["count"] - entry["closed_at"] < TRAINING_CASES]
    options = [(score(policy, cases), policy) for policy in candidates if policy not in blocked]
    if not options:
        return None
    training_cost, candidate = min(options, key=lambda option: option[0])
    if training_cost >= incumbent_cost:
        return None
    state["generation"] += 1
    return {"generation": state["generation"], "parent": active["generation"] if active else None,
            "policy": candidate, "training_cases": len(cases), "training_through": state["count"],
            "training_cost": training_cost, "training_control_cost": incumbent_cost,
            "control": incumbent, "validation": []}


def archive(state: dict, proposal: dict, status: str) -> None:
    state["archive"] = [*state["archive"], {**proposal, "status": status, "closed_at": state["count"]}][-12:]


def review_observation(state: dict, case: dict) -> None:
    checks, signals = case["checks"], case["signals"]
    base_cost = cost(state["baseline"], checks)
    active = state["active"]
    if active:
        current_cost = cost(apply_policy(active["policy"], signals), checks)
        state["losses"] = state["losses"] + 1 if current_cost > base_cost else 0
        if state["losses"] == 2:
            archive(state, active, "retired")
            state["active"], state["losses"] = None, 0

    pending = state["pending"]
    if pending is None:
        return
    pending["validation"].append({"case": case["name"], "baseline": base_cost,
                                  "control": cost(apply_policy(pending["control"], signals), checks),
                                  "candidate": cost(apply_policy(pending["policy"], signals), checks)})
    if len(pending["validation"]) != VALIDATION_CASES:
        return
    rows = pending["validation"]
    totals = {field: sum(row[field] for row in rows) for field in ("baseline", "control", "candidate")}
    improved = totals["candidate"] < min(totals["baseline"], totals["control"])
    improved = improved and sum(row["candidate"] <= row["control"] for row in rows) >= 2
    finished = {**pending, "holdout_cost": totals}
    archive(state, finished, "accepted" if improved else "rejected")
    if improved:
        state["active"], state["losses"] = finished, 0
    state["pending"] = None


def run_discovery(db: Connection, project: str, context: str, signals: list[str],
                  sample: dict | None) -> dict[str, object]:
    if sample is not None:
        db.execute("BEGIN IMMEDIATE")
    response: dict[str, object] = {"project": project, "context": context, "external_requests": 0}
    if is_paused(db, project):
        return {**response, "status": "paused"}
    scope = (project, context)
    row = db.execute("SELECT state FROM discovery_tracks WHERE project=? AND context=?", scope).fetchone()
    if row is None and sample is None:
        return {**response, "status": "collecting", "cases": 0, "needed": TRAINING_CASES}
    state = json.loads(row[0]) if row else {"baseline": list(sample["checks"]), "generation": 0, "count": 0,
                                            "active": None, "pending": None, "archive": [], "losses": 0}
    if sample is not None:
        previous = db.execute("""
            SELECT sample FROM discovery_samples WHERE project=? AND context=? AND case_name=?
        """, (*scope, sample["name"])).fetchone()
        if previous and json.loads(previous[0]) != sample:
            raise ValueError("Ese caso ya tiene evidencia. Usa un caso nuevo si cambian las mediciones.")
        if set(state["baseline"]) != set(sample["checks"]):
            raise ValueError("Mide las mismas comprobaciones. Usa otro contexto si cambian.")
        if previous is None:
            db.execute("INSERT INTO discovery_samples (project, context, case_name, sample) VALUES (?, ?, ?, ?)",
                       (*scope, sample["name"], json.dumps(sample)))
            capture(db, *scope, "diagnostic", sample["name"],
                    {"cues": sample["signals"], "results": {name: item["passed"] for name, item in sample["checks"].items()}})
            state["count"] += 1
            review_observation(state, sample)
            if state["pending"] is None and state["count"] >= TRAINING_CASES:
                rows = db.execute("""
                    SELECT sample FROM discovery_samples WHERE project=? AND context=? ORDER BY id DESC LIMIT ?
                """, (*scope, TRAINING_WINDOW))
                state["pending"] = generate(state, [json.loads(item[0]) for item in rows])
            db.execute("""
                INSERT INTO discovery_tracks VALUES (?, ?, ?)
                ON CONFLICT(project, context) DO UPDATE SET state=excluded.state
            """, (*scope, json.dumps(state)))
    active, pending = state["active"], state["pending"]
    status = "adapted" if active else "evaluating" if pending else "collecting"
    return {**response, "status": status, "cases": state["count"], "baseline": state["baseline"],
            "order": apply_policy(active["policy"], signals) if active else state["baseline"],
            "active": active, "pending": pending, "history": state["archive"],
            "needed": max(0, TRAINING_CASES - state["count"])}
