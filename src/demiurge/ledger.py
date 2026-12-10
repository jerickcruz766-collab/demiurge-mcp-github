"""Local configuration and request counts. API keys stay outside SQLite."""

import json
import math
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .client import ProviderError, Reply, TOKEN_LAB_RETRY_MIN_WAIT, TOKEN_LAB_RETRY_STATUSES, retry_after_seconds
from .cognition import MemoryEvent, capture
from .learning import Observation, record

REMOTE_RPM = 5
REMOTE_DAILY = 25


@dataclass(frozen=True)
class Profile:
    provider: str
    model: str
    delegate: bool
    reasoning: str = ""


class Ledger:
    @staticmethod
    def default_directory() -> Path:
        return Path(os.environ.get("DEMIURGE_HOME") or Path.home() / ".demiurge")

    def __init__(self, directory: Path | None = None):
        directory = directory or self.default_directory()
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "ledger.sqlite3"
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (
                    provider TEXT PRIMARY KEY, model TEXT NOT NULL, delegate INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS model_preferences (
                    provider TEXT PRIMARY KEY, model TEXT NOT NULL, reasoning TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY,
                    provider TEXT NOT NULL,
                    started REAL NOT NULL,
                    day_utc TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'pending',
                    input_tokens INTEGER,
                    output_tokens INTEGER
                );
                CREATE INDEX IF NOT EXISTS attempts_window ON attempts(provider, started);
                CREATE INDEX IF NOT EXISTS attempts_day ON attempts(day_utc, provider);
                CREATE TABLE IF NOT EXISTS image_shares (
                    token TEXT PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL,
                    path TEXT NOT NULL, digest TEXT NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cooldowns (
                    provider TEXT PRIMARY KEY, retry_at REAL NOT NULL, status INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS work_checkpoints (
                    name TEXT PRIMARY KEY, snapshot TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_workflows (
                    name TEXT NOT NULL, revision INTEGER NOT NULL, snapshot TEXT NOT NULL,
                    PRIMARY KEY(name, revision)
                );
                CREATE TABLE IF NOT EXISTS file_check_cache (
                    fingerprint TEXT PRIMARY KEY, outcome TEXT NOT NULL, evidence TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_waits (
                    name TEXT PRIMARY KEY, state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS learning_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL, context TEXT NOT NULL, strategy TEXT NOT NULL, workflow TEXT NOT NULL,
                    reward INTEGER NOT NULL CHECK(reward BETWEEN -1 AND 1),
                    regression INTEGER NOT NULL CHECK(regression IN (0, 1)),
                    UNIQUE(project, context, strategy, workflow)
                );
                CREATE TABLE IF NOT EXISTS paused_learning (project TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS learning_hypotheses (
                    project TEXT NOT NULL, context TEXT NOT NULL, idea TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(project, context, idea)
                );
                CREATE TABLE IF NOT EXISTS discovery_tracks (
                    project TEXT NOT NULL, context TEXT NOT NULL, state TEXT NOT NULL,
                    PRIMARY KEY(project, context)
                );
                CREATE TABLE IF NOT EXISTS discovery_samples (
                    id INTEGER PRIMARY KEY, project TEXT NOT NULL, context TEXT NOT NULL,
                    case_name TEXT NOT NULL, sample TEXT NOT NULL, UNIQUE(project, context, case_name)
                );
                CREATE TABLE IF NOT EXISTS cognitive_episodes (
                    id INTEGER PRIMARY KEY, project TEXT NOT NULL, context TEXT NOT NULL, source TEXT NOT NULL,
                    episode TEXT NOT NULL, data TEXT NOT NULL, forecast TEXT NOT NULL,
                    UNIQUE(project, context, source, episode)
                );
                CREATE INDEX IF NOT EXISTS cognitive_recall ON cognitive_episodes(project, context, id);
                CREATE TABLE IF NOT EXISTS cognitive_states (
                    project TEXT NOT NULL, context TEXT NOT NULL, updated INTEGER NOT NULL, state TEXT NOT NULL,
                    PRIMARY KEY(project, context)
                );
                CREATE TABLE IF NOT EXISTS workspace_test_events (
                    event TEXT PRIMARY KEY, runner TEXT NOT NULL, evidence TEXT NOT NULL,
                    passed INTEGER NOT NULL CHECK(passed IN (0, 1)), observed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS self_improve_artifacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL, kind TEXT NOT NULL,
                    digest TEXT NOT NULL, parent_digest TEXT,
                    payload TEXT NOT NULL, created REAL NOT NULL,
                    UNIQUE(project, kind, digest)
                );
                CREATE INDEX IF NOT EXISTS self_improve_artifacts_kind
                    ON self_improve_artifacts(project, kind, created);
                CREATE TABLE IF NOT EXISTS self_improve_fixtures (
                    id TEXT PRIMARY KEY,
                    project TEXT NOT NULL, kind TEXT NOT NULL,
                    digest TEXT NOT NULL, holdout INTEGER NOT NULL CHECK(holdout IN (0, 1)),
                    payload TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS self_improve_fixtures_project
                    ON self_improve_fixtures(project, kind);
                CREATE TABLE IF NOT EXISTS self_improve_gate (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL, kind TEXT NOT NULL,
                    candidate_digest TEXT NOT NULL, baseline_digest TEXT NOT NULL,
                    accepted INTEGER NOT NULL CHECK(accepted IN (0, 1)),
                    reason TEXT NOT NULL, verdict TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS self_improve_gate_recent
                    ON self_improve_gate(project, created);
                CREATE TABLE IF NOT EXISTS self_improve_state (
                    project TEXT PRIMARY KEY,
                    generation INTEGER NOT NULL DEFAULT 0,
                    mutations INTEGER NOT NULL DEFAULT 0,
                    day_utc TEXT NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS drift_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL, step TEXT NOT NULL,
                    score INTEGER NOT NULL CHECK(score BETWEEN 0 AND 100),
                    threshold INTEGER NOT NULL, escalated INTEGER NOT NULL CHECK(escalated IN (0, 1)),
                    signals TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS drift_events_recent ON drift_events(project, created);
                CREATE TABLE IF NOT EXISTS swarm_boards (
                    id TEXT PRIMARY KEY,
                    project TEXT NOT NULL, goal TEXT NOT NULL,
                    state TEXT NOT NULL, digest TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS swarm_boards_project ON swarm_boards(project, updated);
                CREATE TABLE IF NOT EXISTS swarm_neurons (
                    board_id TEXT NOT NULL, name TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(board_id, name)
                );
                CREATE TABLE IF NOT EXISTS swarm_messages (
                    board_id TEXT NOT NULL, seq INTEGER NOT NULL,
                    sender TEXT NOT NULL, recipient TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL,
                    PRIMARY KEY(board_id, seq)
                );
                CREATE TABLE IF NOT EXISTS swarm_steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    board_id TEXT NOT NULL, turn INTEGER NOT NULL,
                    decision TEXT NOT NULL, score REAL NOT NULL,
                    stop_reason TEXT NOT NULL, external_requests INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS swarm_steps_board ON swarm_steps(board_id, id);
                CREATE TABLE IF NOT EXISTS subagent_runs (
                    run_id TEXT PRIMARY KEY,
                    project TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    status TEXT NOT NULL,
                    draft TEXT NOT NULL DEFAULT '{}',
                    submission_digest TEXT NOT NULL DEFAULT '',
                    files_meta TEXT NOT NULL DEFAULT '{}',
                    checks TEXT NOT NULL DEFAULT '[]',
                    snapshots TEXT NOT NULL DEFAULT '{}',
                    receipt TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS subagent_runs_project
                    ON subagent_runs(project, updated_at);
                CREATE TABLE IF NOT EXISTS project_profiles (
                    project TEXT PRIMARY KEY,
                    digest TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    updated REAL NOT NULL
                );
            """)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save_profile(self, profile: Profile) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO profiles VALUES (?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET model=excluded.model, delegate=excluded.delegate
            """, (profile.provider, profile.model, profile.delegate))
            self._save_reasoning(db, profile.provider, profile.model, profile.reasoning)

    @staticmethod
    def _save_reasoning(db: sqlite3.Connection, provider: str, model: str, reasoning: str) -> None:
        if reasoning:
            db.execute("""
                INSERT INTO model_preferences VALUES (?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET model=excluded.model, reasoning=excluded.reasoning
            """, (provider, model, reasoning))
        else:
            db.execute("DELETE FROM model_preferences WHERE provider=?", (provider,))

    def set_model(self, previous: Profile, model: str, reasoning: str) -> bool:
        with self.connect() as db:
            change = db.execute("""
                UPDATE profiles SET model=?
                WHERE provider=? AND model=? AND COALESCE((
                    SELECT reasoning FROM model_preferences WHERE provider=? AND model=?
                ), '')=?
            """, (model, previous.provider, previous.model, previous.provider, previous.model, previous.reasoning))
            if change.rowcount != 1:
                return False
            self._save_reasoning(db, previous.provider, model, reasoning)
            return True

    def profiles(self) -> dict[str, Profile]:
        with self.connect() as db:
            return {
                provider: Profile(provider, model, bool(delegate), reasoning)
                for provider, model, delegate, reasoning in db.execute("""
                    SELECT p.provider, p.model, p.delegate, COALESCE(m.reasoning, '')
                    FROM profiles p LEFT JOIN model_preferences m ON p.provider=m.provider AND p.model=m.model
                """)
            }

    def set_delegation(self, provider: str, delegate: bool) -> bool:
        with self.connect() as db:
            change = db.execute("UPDATE profiles SET delegate=? WHERE provider=?", (delegate, provider))
            return change.rowcount == 1

    def disable(self, provider: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM profiles WHERE provider=?", (provider,))
            db.execute("DELETE FROM model_preferences WHERE provider=?", (provider,))

    def save_checkpoint(self, name: str, snapshot: dict[str, object], *, create_only: bool = False) -> None:
        with self.connect() as db:
            if create_only:
                stored = json.dumps(snapshot, ensure_ascii=False)
                request = db.execute("INSERT INTO work_checkpoints VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
                                     (name, stored))
                if not request.rowcount:
                    row = db.execute("SELECT snapshot FROM work_checkpoints WHERE name=?", (name,)).fetchone()
                    if json.loads(row[0]) != snapshot:
                        raise FileExistsError("Ya existe un punto de control distinto. Elige otro nombre.")
                return
            db.execute(
                """INSERT INTO work_checkpoints VALUES (?, ?)
                   ON CONFLICT(name) DO UPDATE SET snapshot=excluded.snapshot""",
                (name, json.dumps(snapshot, ensure_ascii=False)),
            )

    def load_checkpoint(self, name: str) -> dict[str, object] | None:
        with self.connect() as db:
            row = db.execute("SELECT snapshot FROM work_checkpoints WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def read_file_check(self, fingerprint: str) -> tuple[str, str] | None:
        with self.connect() as db:
            return db.execute("SELECT outcome, evidence FROM file_check_cache WHERE fingerprint = ?",
                              (fingerprint,)).fetchone()

    def save_file_check(self, fingerprint: str, outcome: str, evidence: str) -> None:
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO file_check_cache VALUES (?, ?, ?)", (fingerprint, outcome, evidence))
            db.execute("DELETE FROM file_check_cache WHERE rowid <= (SELECT MAX(rowid) - 256 FROM file_check_cache)")

    def read_wait(self, name: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT state FROM project_waits WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_wait(self, name: str, state: dict) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO project_waits VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET state=excluded.state",
                       (name, json.dumps(state, ensure_ascii=False)))

    def load_workflow(self, name: str, revision: int | None = None) -> tuple[int, dict] | None:
        with self.connect() as db:
            row = db.execute(
                """SELECT revision, snapshot FROM project_workflows
                   WHERE name=? AND (? IS NULL OR revision=?)
                   ORDER BY revision DESC LIMIT 1""",
                (name, revision, revision),
            ).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def append_workflow(self, name: str, revision: int, snapshot: dict, *, observed: Observation | None = None,
                        memory_event: MemoryEvent | None = None) -> bool:
        with self.connect() as db:
            change = db.execute(
                """INSERT INTO project_workflows (name, revision, snapshot)
                   SELECT ?, ?, ? WHERE ? = COALESCE(
                       (SELECT MAX(revision) FROM project_workflows WHERE name=?), 0
                   )""",
                (name, revision + 1, json.dumps(snapshot, ensure_ascii=False), revision, name),
            )
            if change.rowcount != 1:
                return False
            if observed is not None:
                record(db, name, observed)
            if memory_event is not None:
                capture(db, memory_event.project, memory_event.context, "workflow", memory_event.episode,
                        {"cues": memory_event.cues, "results": memory_event.results})
            return True

    def reserve(self, provider: str, remote: bool, *, reconnect: bool = False) -> int:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            if remote:
                paused = db.execute(
                    "SELECT status, retry_at FROM cooldowns WHERE provider=? AND retry_at>?", (provider, now)
                ).fetchone()
                if paused and (not reconnect or provider == "amd"):
                    previous_status, retry_at = paused
                    temporary_error = previous_status in TOKEN_LAB_RETRY_STATUSES
                    reason = "reported_quota" if previous_status == 200 else "provider_pause"
                    message = ("El proveedor está en pausa tras un error temporal." if temporary_error else
                               "El proveedor está en pausa por un límite reciente.")
                    status = previous_status if temporary_error else 429
                    raise ProviderError(message, status, str(math.ceil(retry_at - now)), reason=reason)
                minute_count = db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE provider=? AND started>?", (provider, now - 60)
                ).fetchone()[0]
                day_count = db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE provider=? AND day_utc=?", (provider, day)
                ).fetchone()[0]
                if minute_count >= REMOTE_RPM or day_count >= REMOTE_DAILY:
                    raise ProviderError("Se alcanzó el límite local de Demiurge. Consulta demiurge status.", 429,
                                        reason="local_quota")
            cursor = db.execute(
                "INSERT INTO attempts (provider, started, day_utc) VALUES (?, ?, ?)", (provider, now, day)
            )
            return cursor.lastrowid

    def note_limit(self, provider: str, error: ProviderError) -> None:
        if not error.upstream:
            return
        now = time.time()
        delay = retry_after_seconds(error.retry_after, now)
        if provider == "amd" and error.status in TOKEN_LAB_RETRY_STATUSES:
            delay = max(TOKEN_LAB_RETRY_MIN_WAIT, delay or 0)
        elif error.status in {402, 429}:
            if delay is None:
                delay = 3600 if error.status == 402 else 60
            delay = min(7 * 86400, max(1, delay))
        else:
            return
        self.pause(provider, now + delay, error.status)

    def note_quota_window(self, provider: str, seconds: float) -> None:
        self.pause(provider, time.time() + seconds, 200)

    def pause(self, provider: str, retry_at: float, status: int) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT INTO cooldowns VALUES (?, ?, ?)
                   ON CONFLICT(provider) DO UPDATE SET
                     status=CASE WHEN excluded.retry_at >= cooldowns.retry_at
                                 THEN excluded.status ELSE cooldowns.status END,
                     retry_at=MAX(cooldowns.retry_at, excluded.retry_at)""",
                (provider, retry_at, status),
            )

    def clear_cooldown(self, provider: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM cooldowns WHERE provider=?", (provider,))

    def finish(self, attempt_id: int, reply: Reply | None) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE attempts SET outcome=?, input_tokens=?, output_tokens=? WHERE id=?",
                ("ok", reply.input_tokens, reply.output_tokens, attempt_id) if reply else
                ("error", None, None, attempt_id),
            )

    def status(self) -> dict:
        day = datetime.now(timezone.utc).date().isoformat()
        with self.connect() as db:
            rows = db.execute("""
                SELECT provider, COUNT(*), SUM(outcome='ok'), SUM(outcome='error'),
                    SUM(outcome='pending'), SUM(input_tokens), SUM(output_tokens),
                    SUM(input_tokens IS NOT NULL), SUM(output_tokens IS NOT NULL)
                FROM attempts WHERE day_utc=? GROUP BY provider ORDER BY provider
            """, (day,)).fetchall()
            paused = db.execute(
                "SELECT provider, retry_at, status FROM cooldowns WHERE retry_at > ?", (time.time(),)
            ).fetchall()
        columns = (
            "provider", "attempts", "completed", "failed", "pending",
            "reported_input_tokens", "reported_output_tokens", "input_samples", "output_samples",
        )
        return {
            "day_utc": day,
            "local_remote_limits": {"requests_per_minute": REMOTE_RPM, "requests_per_day": REMOTE_DAILY},
            "today": [dict(zip(columns, row)) for row in rows],
            "paused": [
                {"provider": provider, "retry_at": datetime.fromtimestamp(retry, timezone.utc).isoformat(),
                 "status": code, "source": "provider_response" if code == 200 else "provider_error"}
                for provider, retry, code in paused
            ],
        }

    def activity(self, days: int = 7) -> dict:
        """Summarize the local attempt registry for the activity panel."""
        days = max(1, min(30, int(days)))
        today = datetime.now(timezone.utc).date()
        start = today - timedelta(days=days - 1)
        with self.connect() as db:
            rows = db.execute("""
                SELECT day_utc, provider, COUNT(*), SUM(outcome='ok'), SUM(outcome='error'),
                       SUM(outcome='pending'), SUM(input_tokens), SUM(output_tokens)
                FROM attempts WHERE day_utc >= ?
                GROUP BY day_utc, provider ORDER BY day_utc, provider
            """, (start.isoformat(),)).fetchall()
            recent = db.execute("""
                SELECT provider, started, outcome, input_tokens, output_tokens
                FROM attempts WHERE day_utc >= ? ORDER BY started DESC LIMIT 60
            """, (start.isoformat(),)).fetchall()
            paused = db.execute(
                "SELECT COUNT(*) FROM cooldowns WHERE retry_at > ?", (time.time(),)
            ).fetchone()[0]
            context = {
                "checkpoints": db.execute("SELECT COUNT(*) FROM work_checkpoints").fetchone()[0],
                "workflows": db.execute("SELECT COUNT(DISTINCT name) FROM project_workflows").fetchone()[0],
                "subagents": db.execute("SELECT COUNT(*) FROM subagent_runs").fetchone()[0],
                "checks": db.execute("SELECT COUNT(*) FROM workspace_test_events").fetchone()[0],
            }
        series = {
            (start + timedelta(days=index)).isoformat(): {
                "day": (start + timedelta(days=index)).isoformat(),
                "attempts": 0, "ok": 0, "failed": 0, "pending": 0,
                "input_tokens": 0, "output_tokens": 0,
            }
            for index in range(days)
        }
        providers: dict[str, dict] = {}
        for day, provider, attempts, ok, failed, pending, input_tokens, output_tokens in rows:
            counts = {
                "attempts": attempts, "ok": ok, "failed": failed, "pending": pending,
                "input_tokens": input_tokens, "output_tokens": output_tokens,
            }
            series[day] = {
                **series[day],
                **{key: series[day][key] + (value or 0) for key, value in counts.items()},
            }
            entry = providers.setdefault(provider, {
                "provider": provider, "attempts": 0, "ok": 0, "failed": 0, "pending": 0,
                "input_tokens": 0, "output_tokens": 0,
            })
            for key, value in counts.items():
                entry[key] += value or 0
        ordered = [series[(start + timedelta(days=index)).isoformat()] for index in range(days)]
        totals = {
            key: sum(item[key] for item in ordered)
            for key in ("attempts", "ok", "failed", "pending", "input_tokens", "output_tokens")
        }
        return {
            "days": days,
            "start": start.isoformat(),
            "end": today.isoformat(),
            "series": ordered,
            "providers": sorted(providers.values(), key=lambda item: (-item["attempts"], item["provider"])),
            "totals": totals,
            "today": series[today.isoformat()],
            "paused": paused,
            "context": context,
            "recent": [
                {"provider": provider, "started": datetime.fromtimestamp(started, timezone.utc).isoformat(),
                 "outcome": outcome, "input_tokens": input_tokens, "output_tokens": output_tokens}
                for provider, started, outcome, input_tokens, output_tokens in recent
            ],
        }

    # -- Self-improvement gate, fixtures, budget and drift audit --------------

    def save_self_improve_artifact(self, project: str, kind: str, digest: str,
                                   payload: dict, parent_digest: str | None = None) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO self_improve_artifacts (project, kind, digest, parent_digest, payload, created)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(project, kind, digest) DO UPDATE SET
                    parent_digest=excluded.parent_digest, payload=excluded.payload
            """, (project, kind, digest, parent_digest, json.dumps(payload, ensure_ascii=False), time.time()))

    def self_improve_artifacts(self, project: str, kind: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT digest, parent_digest, payload, created FROM self_improve_artifacts
                WHERE project=? AND kind=? ORDER BY created, id
            """, (project, kind)).fetchall()
        return [{"digest": digest, "parent_digest": parent,
                 "payload": json.loads(payload), "created": created}
                for digest, parent, payload, created in rows]

    def save_self_improve_fixture(self, project: str, fixture_id: str, kind: str,
                                  digest: str, payload: dict, *, holdout: bool) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO self_improve_fixtures (id, project, kind, digest, holdout, payload, created)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    digest=excluded.digest, holdout=excluded.holdout, payload=excluded.payload
            """, (fixture_id, project, kind, digest, int(holdout),
                  json.dumps(payload, ensure_ascii=False), time.time()))

    def self_improve_fixtures(self, project: str, kind: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, digest, holdout, payload FROM self_improve_fixtures
                WHERE project=? AND kind=? ORDER BY id
            """, (project, kind)).fetchall()
        return [{"id": fixture_id, "digest": digest, "holdout": bool(holdout),
                 "payload": json.loads(payload)}
                for fixture_id, digest, holdout, payload in rows]

    def record_self_improve_gate(self, project: str, kind: str, candidate_digest: str,
                                 baseline_digest: str, accepted: bool, reason: str,
                                 verdict: dict) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO self_improve_gate
                    (project, kind, candidate_digest, baseline_digest, accepted, reason, verdict, created)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (project, kind, candidate_digest, baseline_digest, int(accepted),
                  reason, json.dumps(verdict, ensure_ascii=False), time.time()))

    def self_improve_budget(self, project: str, *, mutations_per_generation: int = 8,
                            generations_per_day: int = 3) -> dict:
        day = datetime.now(timezone.utc).date().isoformat()
        with self.connect() as db:
            row = db.execute("""
                SELECT generation, mutations, day_utc FROM self_improve_state WHERE project=?
            """, (project,)).fetchone()
        if row is None or row[2] != day:
            generation, mutations = 0, 0
        else:
            generation, mutations = row[0], row[1]
        return {
            "project": project, "day_utc": day, "generation": generation, "mutations": mutations,
            "mutations_per_generation": mutations_per_generation,
            "generations_per_day": generations_per_day,
            "can_mutate": mutations < mutations_per_generation and generation < generations_per_day,
        }

    def spend_self_improve_mutation(self, project: str, *, mutations_per_generation: int = 8,
                                    generations_per_day: int = 3) -> dict:
        budget = self.self_improve_budget(project, mutations_per_generation=mutations_per_generation,
                                          generations_per_day=generations_per_day)
        if not budget["can_mutate"]:
            return budget
        generation, mutations = budget["generation"], budget["mutations"] + 1
        if mutations >= mutations_per_generation:
            generation, mutations = generation + 1, 0
        with self.connect() as db:
            db.execute("""
                INSERT INTO self_improve_state (project, generation, mutations, day_utc, updated)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project) DO UPDATE SET
                    generation=excluded.generation, mutations=excluded.mutations,
                    day_utc=excluded.day_utc, updated=excluded.updated
            """, (project, generation, mutations, budget["day_utc"], time.time()))
        return {**budget, "generation": generation, "mutations": mutations, "can_mutate": True}

    def record_drift(self, project: str, step: str, score: int, threshold: int,
                     escalated: bool, signals: dict) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO drift_events (project, step, score, threshold, escalated, signals, created)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (project, step, score, threshold, int(escalated),
                  json.dumps(signals, ensure_ascii=False), time.time()))

    def drift_events(self, project: str, limit: int = 50) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT step, score, threshold, escalated, signals, created FROM drift_events
                WHERE project=? ORDER BY created DESC, id DESC LIMIT ?
            """, (project, limit)).fetchall()
        return [{"step": step, "score": score, "threshold": threshold, "escalated": bool(escalated),
                 "signals": json.loads(signals), "created": created}
                for step, score, threshold, escalated, signals, created in rows]

    # -- Swarm neuronal -------------------------------------------------------

    def save_swarm_board(self, project: str, board_id: str, goal: str, state: dict) -> None:
        """Persist the whole board state and its neurons in one transaction."""
        now = time.time()
        payload = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO swarm_boards (id, project, goal, state, digest, created, updated)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    goal=excluded.goal, state=excluded.state, digest=excluded.digest,
                    updated=excluded.updated
            """, (board_id, project, goal, payload, _swarm_digest(state), now, now))
            db.execute("DELETE FROM swarm_neurons WHERE board_id=?", (board_id,))
            for name, neuron in sorted(state.get("neurons", {}).items()):
                db.execute("INSERT INTO swarm_neurons (board_id, name, payload) VALUES (?, ?, ?)",
                           (board_id, name, json.dumps(neuron, ensure_ascii=False, sort_keys=True)))
            for message in state.get("messages", []):
                db.execute("""
                    INSERT INTO swarm_messages (board_id, seq, sender, recipient, kind, payload, created)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(board_id, seq) DO UPDATE SET
                        sender=excluded.sender, recipient=excluded.recipient,
                        kind=excluded.kind, payload=excluded.payload
                """, (board_id, message["seq"], message["sender"], message["recipient"],
                      message["kind"], json.dumps(message.get("payload", {}), ensure_ascii=False), now))

    def load_swarm_board(self, board_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT state, digest FROM swarm_boards WHERE id=?", (board_id,)).fetchone()
            if row is None:
                return None
            state = json.loads(row[0])
            if _swarm_digest(state) != row[1]:
                raise ValueError("El estado del tablero no coincide con su digest.")
            return state

    def swarm_boards(self, project: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, goal, digest, updated FROM swarm_boards
                WHERE project=? ORDER BY updated DESC
            """, (project,)).fetchall()
        return [{"id": board_id, "goal": goal, "digest": digest, "updated": updated}
                for board_id, goal, digest, updated in rows]

    def record_swarm_step(self, board_id: str, turn: int, decision: str, score: float,
                          stop_reason: str, external_requests: int, detail: dict) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO swarm_steps
                    (board_id, turn, decision, score, stop_reason, external_requests, detail, created)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (board_id, turn, decision, float(score), stop_reason, int(external_requests),
                  json.dumps(detail, ensure_ascii=False, sort_keys=True), time.time()))

    def swarm_steps(self, board_id: str, limit: int = 50) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT turn, decision, score, stop_reason, external_requests, detail, created
                FROM swarm_steps WHERE board_id=? ORDER BY id DESC LIMIT ?
            """, (board_id, limit)).fetchall()
        return [{"turn": turn, "decision": decision, "score": score, "stop_reason": stop_reason,
                 "external_requests": external_requests, "detail": json.loads(detail), "created": created}
                for turn, decision, score, stop_reason, external_requests, detail, created in rows]


    def save_subagent_run(self, run: dict) -> None:
        """Persist one subagent run without exposing draft contents in list queries."""
        payload = (
            run["run_id"], run["project"], run["goal"], run["task_type"],
            json.dumps(run["plan"], ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            run["status"],
            json.dumps(run.get("draft", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            run.get("submission_digest", ""),
            json.dumps(run.get("files_meta", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            json.dumps(run.get("checks", []), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            json.dumps(run.get("snapshots", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            json.dumps(run["receipt"], ensure_ascii=False, sort_keys=True, separators=(",", ":")) if run.get("receipt") else None,
            int(run.get("attempts", 0)), run["created_at"], run["updated_at"],
        )
        with self.connect() as db:
            db.execute("""
                INSERT INTO subagent_runs
                    (run_id, project, goal, task_type, plan, status, draft, submission_digest,
                     files_meta, checks, snapshots, receipt, attempts, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    project=excluded.project, goal=excluded.goal, task_type=excluded.task_type,
                    plan=excluded.plan, status=excluded.status, draft=excluded.draft,
                    submission_digest=excluded.submission_digest, files_meta=excluded.files_meta,
                    checks=excluded.checks, snapshots=excluded.snapshots, receipt=excluded.receipt,
                    attempts=excluded.attempts, updated_at=excluded.updated_at
            """, payload)

    def load_subagent_run(self, run_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("""
                SELECT run_id, project, goal, task_type, plan, status, draft, submission_digest,
                       files_meta, checks, snapshots, receipt, attempts, created_at, updated_at
                FROM subagent_runs WHERE run_id=?
            """, (run_id,)).fetchone()
        if row is None:
            return None
        return {
            "run_id": row[0], "project": row[1], "goal": row[2], "task_type": row[3],
            "plan": json.loads(row[4]), "status": row[5], "draft": json.loads(row[6]),
            "submission_digest": row[7], "files_meta": json.loads(row[8]),
            "checks": json.loads(row[9]), "snapshots": json.loads(row[10]),
            "receipt": json.loads(row[11]) if row[11] else None, "attempts": row[12],
            "created_at": row[13], "updated_at": row[14],
        }

    def subagent_runs(self, project: str, limit: int = 20) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""
                SELECT run_id, status, goal, task_type, attempts, updated_at
                FROM subagent_runs WHERE project=? ORDER BY updated_at DESC LIMIT ?
            """, (project, limit)).fetchall()
        return [{"run_id": run_id, "status": status, "goal": goal, "task_type": task_type,
                 "attempts": attempts, "updated_at": updated_at}
                for run_id, status, goal, task_type, attempts, updated_at in rows]

    def save_project_profile(self, project: str, digest: str, profile: dict, updated: float) -> None:
        with self.connect() as db:
            db.execute("""
                INSERT INTO project_profiles (project, digest, profile, updated)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(project) DO UPDATE SET
                    digest=excluded.digest, profile=excluded.profile, updated=excluded.updated
            """, (project, digest, json.dumps(profile, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                  float(updated)))

    def load_project_profile(self, project: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT digest, profile, updated FROM project_profiles WHERE project=?",
                             (project,)).fetchone()
        return {"digest": row[0], "profile": json.loads(row[1]), "updated": row[2]} if row else None


def _swarm_digest(state: dict) -> str:
    """Board digest shared with ``swarm.Board.digest`` without importing it at module load."""
    import hashlib
    body = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
