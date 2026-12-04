"""Local configuration and request counts. API keys stay outside SQLite."""

import json
import math
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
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
