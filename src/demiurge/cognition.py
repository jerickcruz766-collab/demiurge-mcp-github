"""A local associative memory with online predictions and interleaved replay."""

import json
from dataclasses import dataclass
from itertools import combinations, zip_longest
from sqlite3 import Connection

from .learning import is_paused

REPLAY_INTERVAL = 4
RECENT_LIMIT = 48


@dataclass(frozen=True)
class ObservedResult:
    name: str
    present: bool


@dataclass(frozen=True)
class Experience:
    name: str
    cues: list[str]
    results: list[ObservedResult]


@dataclass(frozen=True)
class MemoryEvent:
    project: str
    context: str
    episode: str
    cues: list[str]
    results: dict[str, bool]


def features(cues: list[str]) -> list[str]:
    return ["*", *cues, *(f"{left}+{right}" for left, right in combinations(cues, 2))]


def blank_state() -> dict:
    return {"count": 0, "rapid": {}, "consolidated": {}, "losses": {"rapid": 0.25, "consolidated": 0.25, "base": 0.25},
            "through": 0, "replays": 0, "replayed": [], "scored": 0, "error_sum": 0.0, "baseline_error_sum": 0.0}


def read_state(db: Connection, project: str, context: str) -> dict:
    row = db.execute("SELECT state FROM cognitive_states WHERE project=? AND context=?", (project, context)).fetchone()
    return json.loads(row[0]) if row else blank_state()


def edges(memory: dict, target: str, cues: list[str]) -> tuple[str, list]:
    """Recall the strongest directly supported match, with a cue-free fallback."""
    available = [(cue, memory[cue][target]) for cue in features(cues) if cue in memory and target in memory[cue]]
    conditional = [(cue, edge) for cue, edge in available if cue != "*" and edge[1] >= 2]
    if conditional:
        return max(conditional, key=lambda item: (abs(item[1][0] - 0.5) * item[1][1] / (item[1][1] + 2), item[1][1]))
    return next(iter(available), ("*", [0.5, 0, None, 0]))


def predict(state: dict, target: str, cues: list[str]) -> dict:
    rapid_cue, rapid = edges(state["rapid"], target, cues)
    slow_cue, slow = edges(state["consolidated"], target, cues)
    base = state["rapid"].get("*", {}).get(target, [0.5])[0]
    discrepancy = abs(rapid[0] - slow[0])
    changing = (rapid[0] > 0.5) != (slow[0] > 0.5) and rapid[3] >= 2 and discrepancy >= 0.20
    use_rapid = slow[1] == 0 or (rapid_cue != "*" and slow_cue == "*") or changing
    use_rapid = use_rapid or state["losses"]["rapid"] <= state["losses"]["consolidated"]
    key, (probability, count, _, _) = (rapid_cue, rapid) if use_rapid else (slow_cue, slow)
    return {"result": target, "probability": probability, "cases": count, "cue": None if key == "*" else key,
            "memory": "rapid" if use_rapid else "consolidated", "discrepancy": discrepancy,
            "estimates": {"rapid": rapid[0], "consolidated": slow[0], "base": base}}


def train(memory: dict, episode: dict, rate: float, *, count: bool = True) -> None:
    for cue in features(episode["cues"]):
        links = memory.setdefault(cue, {})
        for target, observed in episode["results"].items():
            current, support, previous, streak = links.get(target, [0.5, 0, None, 0])
            strength = current + rate * (int(observed) - current)
            links[target] = [strength, support + 1, observed, streak + 1 if previous == observed else 1] if count else [
                strength, support, previous, streak,
            ]


def consolidate(db: Connection, scope: tuple[str, str], state: dict) -> None:
    fresh = db.execute("""
        SELECT id, source, episode, data FROM cognitive_episodes
        WHERE project=? AND context=? AND id>? ORDER BY id
    """, (*scope, state["through"])).fetchall()
    old = db.execute("""
        SELECT source, episode, data FROM (SELECT source, episode, data, id FROM cognitive_episodes
            WHERE project=? AND context=? AND id<=? ORDER BY id DESC LIMIT ?)
        ORDER BY id DESC
    """, (*scope, state["through"], RECENT_LIMIT))
    novelty = {tuple(json.loads(row[3])["cues"]) for row in fresh}
    anchors = []
    for source, name, raw in old:
        data = json.loads(raw)
        key = tuple(data["cues"])
        if key in novelty:
            continue
        anchors.append((source, name, data))
        novelty.add(key)
        if len(anchors) == REPLAY_INTERVAL:
            break
    for row, anchor in zip_longest(fresh, anchors):
        if anchor:
            train(state["consolidated"], anchor[2], 0.06, count=False)
        if row:
            train(state["consolidated"], json.loads(row[3]), 0.15)
    state["through"] = fresh[-1][0]
    state["replays"] += 1
    state["replayed"] = [{"source": source, "episode": name} for source, name, _ in anchors]


def capture(db: Connection, project: str, context: str, source: str, name: str, data: dict) -> dict:
    """Update inside the observation transaction. Replaying a request adds no evidence."""
    if is_paused(db, project):
        return {"status": "paused"}
    scope = (project, context)
    stored = db.execute("""
        SELECT data, forecast FROM cognitive_episodes WHERE project=? AND context=? AND source=? AND episode=?
    """, (*scope, source, name)).fetchone()
    if stored:
        if json.loads(stored[0]) != data:
            raise ValueError("Esta experiencia ya se registró. Usa un episodio nuevo para una observación distinta.")
        return {"status": "recorded", "episode": name, "before": json.loads(stored[1])}

    state = read_state(db, *scope)
    forecast = [predict(state, target, data["cues"]) for target in data["results"]]
    known = [item for item in forecast if item["cases"]]
    if known:
        for model, average in state["losses"].items():
            loss = sum((item["estimates"][model] - data["results"][item["result"]]) ** 2 for item in known) / len(known)
            state["losses"][model] += 0.20 * (loss - average)
        state["scored"] += len(known)
        state["error_sum"] += sum((item["probability"] - data["results"][item["result"]]) ** 2 for item in known)
        state["baseline_error_sum"] += sum((item["estimates"]["base"] - data["results"][item["result"]]) ** 2
                                           for item in known)
    db.execute("""
        INSERT INTO cognitive_episodes (project, context, source, episode, data, forecast) VALUES (?, ?, ?, ?, ?, ?)
    """, (*scope, source, name, json.dumps(data, sort_keys=True), json.dumps(forecast)))
    train(state["rapid"], data, 0.45)
    state["count"] += 1
    if state["count"] % REPLAY_INTERVAL == 0:
        consolidate(db, scope, state)
    db.execute("""
        INSERT INTO cognitive_states (project, context, updated, state) VALUES (?, ?, ?, ?)
        ON CONFLICT(project, context) DO UPDATE SET updated=excluded.updated,state=excluded.state
    """, (*scope, db.execute("SELECT last_insert_rowid()").fetchone()[0], json.dumps(state)))
    return {"status": "recorded", "episode": name, "before": forecast}


def recall(db: Connection, project: str, context: str, cues: list[str]) -> dict[str, object]:
    response = {"project": project, "context": context, "cues": cues, "external_requests": 0}
    if is_paused(db, project):
        return {**response, "status": "paused"}
    state = read_state(db, project, context)
    predictions = [predict(state, target, cues) for target in state["rapid"].get("*", {})]
    predictions.sort(key=lambda item: (item["cue"] is None, -item["cases"], item["result"]))
    candidates = []
    if cues:
        for scope, raw in db.execute("""
            SELECT context, state FROM cognitive_states WHERE project=? AND context<>? ORDER BY updated DESC LIMIT 8
        """, (project, context)):
            previous = json.loads(raw)["consolidated"]
            for cue in features(cues)[1:]:
                for result, edge in previous.get(cue, {}).items():
                    if edge[1] >= 3 and abs(edge[0] - 0.5) >= 0.15:
                        candidates.append({"context": scope, "cue": cue, "result": result, "probability": edge[0],
                                           "cases": edge[1], "needs_local_test": True})
    candidates.sort(key=lambda item: (-abs(item["probability"] - 0.5), -item["cases"], item["context"], item["result"]))
    related = []
    for source, name, raw in db.execute("""
        SELECT source, episode, data FROM cognitive_episodes WHERE project=? AND context=? ORDER BY id DESC LIMIT ?
    """, (project, context, RECENT_LIMIT)):
        episode = json.loads(raw)
        overlap = set(cues).intersection(episode["cues"])
        if overlap:
            related.append((len(overlap) / len(set(cues).union(episode["cues"])), {"source": source, "episode": name, **episode}))
    related.sort(key=lambda item: item[0], reverse=True)
    focus = max((item for item in predictions if item["cue"]),
                key=lambda item: 1 - abs(item["probability"] - 0.5) * 2 + item["discrepancy"],
                default=None)
    next_test = None
    if focus and focus["cue"]:
        cue = focus["cue"].split("+")[0]
        next_test = {"result": focus["result"], "change_cue": cue, "keep": [item for item in cues if item != cue],
                     "reason": "Contrasta el resultado con y sin esa señal en casos comparables."}
    elif candidates:
        first = candidates[0]
        next_test = {"result": first["result"], "change_cue": first["cue"].split("+")[0],
                     "reason": "Hay una asociación en otro contexto del proyecto. Compruébala aquí."}
    return {**response, "status": "available", "episodes": state["count"], "consolidations": state["replays"],
            "replayed": state["replayed"], "scored_predictions": state["scored"],
            "mean_prediction_error": state["error_sum"] / state["scored"] if state["scored"] else None,
            "baseline_prediction_error": state["baseline_error_sum"] / state["scored"] if state["scored"] else None,
            "predictions": predictions[:12], "related": [item[1] for item in related[:4]],
            "analogies": candidates[:4], "next_test": next_test}
