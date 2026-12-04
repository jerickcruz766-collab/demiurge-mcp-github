"""Run the local parts of a saved work plan and return decisions to the user."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from time import sleep, time

from .development import work_name
from .ledger import Ledger
from .local_checks import Artifact, LocalCheck, file_metadata, inspect_file, read_artifact, relative_check_path
from .workflow import Verification, dependency_ids, is_passed, project_workflow
from .workspace import Workspace


def run_project_checks(ledger: Ledger, workspace: Workspace, name: str, revision: int | None = None, *,
                       captured: dict[tuple[str, bool], Artifact] | None = None) -> dict:
    current = project_workflow(ledger, name, operation="status", details=True)
    if current["status"] == "missing" or (revision is not None and revision != current["revision"]):
        raise ValueError("Consulta el estado actual del plan y usa su revisión antes de ejecutar comprobaciones.")
    if current["status"] in {"clarify", "specify_complete", "review_needed"}:
        current.pop("workflow")
        return {**current, "local_checks": []}

    tasks = current["workflow"]["plan"]["tasks"]
    checks = {task["id"]: LocalCheck(**task["local_check"]) for task in tasks if "local_check" in task}
    ancestors = {task_id: dependency_ids(tasks, task_id) for task_id in checks}
    artifacts = dict(captured or {})

    reports: dict[int, dict] = {}
    passed_now: set[int] = set()
    if checks:
        with ThreadPoolExecutor(max_workers=min(len(checks), 3)) as pool:
            while ready := [task_id for task_id in checks if task_id not in reports
                            and ancestors[task_id].intersection(checks) <= passed_now
                            and all(is_passed(current["workflow"]["results"], parent)
                                    for parent in ancestors[task_id])]:
                futures = {}
                for task_id in ready:
                    check = checks[task_id]
                    read_content = check.kind != "file_exists"
                    key = check.path, read_content
                    if key not in artifacts:
                        artifacts[key] = read_artifact(workspace.root, check.path, read_content=read_content)
                    futures[task_id] = pool.submit(inspect_file, check, artifacts[key], ledger)
                for task_id, future in futures.items():
                    inspection = future.result()
                    outcome, evidence = inspection.outcome, inspection.evidence
                    report = {"task": task_id, "kind": checks[task_id].kind, "outcome": outcome, "evidence": evidence}
                    if inspection.artifact_sha256 is not None:
                        report.update(artifact_sha256=inspection.artifact_sha256, reused=inspection.reused)
                    reports[task_id] = report
                    if outcome == "blocked":
                        continue
                    current = project_workflow(ledger, name, operation="verify", revision=current["revision"],
                                               result=Verification(task_id, outcome, evidence), details=True,
                                               artifact_sha256=inspection.artifact_sha256)
                    if changes := current.get("verification_changes"):
                        if changes["task"] == task_id:
                            report["verification_changes"] = changes
                    if outcome == "passed":
                        passed_now.add(task_id)

    current.pop("workflow")
    blocked = [task_id for task_id, report in reports.items() if report["outcome"] == "blocked"]
    if blocked:
        current.update(status="local_check_blocked", next_step="Resuelve los bloqueos indicados y vuelve a comprobar.")
    return {**current, "local_checks": list(reports.values()),
            "waiting_checks": [task_id for task_id in checks if task_id not in reports]}


def file_signatures(workspace: Workspace, paths: list[str]) -> tuple:
    signatures = []
    for path in paths:
        try:
            _, info = file_metadata(workspace.root, relative_check_path(path))
            signatures.append((info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino, info.st_mode))
        except OSError as error:
            signatures.append((type(error).__name__, error.errno))
    return tuple(signatures)


@contextmanager
def exclusive_watch(ledger: Ledger, name: str):
    # A separate SQLite lock is released by the OS if the watching process exits.
    lock = sqlite3.connect(ledger.path.with_name(f"wait-{name}.sqlite3"), timeout=0)
    try:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if str(error) == "database is locked" or getattr(error, "sqlite_errorcode", None) in (5, 6):
                raise ValueError("Otra terminal ya está vigilando este plan.") from None
            raise
        yield
    finally:
        lock.close()


def definition_digest(snapshot: dict) -> str:
    payload = json.dumps([snapshot["specification"], snapshot["plan"]], sort_keys=True, ensure_ascii=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def watch_project_checks(ledger: Ledger, workspace: Workspace, name: str, revision: int | None,
                         *, seconds: int | None, interval: int = 5) -> dict:
    if seconds is not None and (not 1 <= seconds <= 3600 or not 1 <= interval <= 30):
        raise ValueError("Usa una espera de 1 a 3600 segundos y un intervalo de 1 a 30 segundos.")
    name = work_name(name)
    with exclusive_watch(ledger, name):
        initial = ledger.load_workflow(name)
        if initial is None or (revision is not None and initial[0] != revision):
            raise ValueError("Consulta la revisión actual del plan antes de iniciar el seguimiento.")
        state = ledger.read_wait(name)
        if seconds is not None:
            if state and state["watch"] == "waiting" and time() < state["deadline"]:
                raise ValueError("Ya hay una espera pendiente. Retómala con --resume-watch.")
            state = {"definition": definition_digest(initial[1]), "deadline": time() + seconds, "interval": interval,
                     "watch": "waiting", "runs": 0, "result": None, "files": None}
            ledger.save_wait(name, state)
        elif state is None:
            raise ValueError("Este plan no tiene una espera guardada. Iníciala con --watch.")
        if state["watch"] != "waiting":
            if definition_digest(initial[1]) != state["definition"]:
                return {"name": name, "watch": "plan_changed", "runs": state["runs"], "external_requests": 0}
            return watch_summary(name, state)

        plan = initial[1]["plan"]
        sources = sorted({(check["path"], check["kind"] != "file_exists")
                          for task in (plan["tasks"] if plan else []) if (check := task.get("local_check"))})
        paths = sorted({path for path, _ in sources})
        last_metadata = None
        while True:
            latest = ledger.load_workflow(name)
            if latest is None or definition_digest(latest[1]) != state["definition"]:
                state.update(watch="plan_changed", result=None)
                break
            remaining = state["deadline"] - time()
            if remaining <= 0:
                state["watch"] = "time_limit"
                break
            metadata = file_signatures(workspace, paths)
            if metadata != last_metadata or state["result"] is None or state["result"]["revision"] != latest[0]:
                captured = {(path, content): read_artifact(workspace.root, path, read_content=content)
                            for path, content in sources}
                identities = [artifact.digest or (artifact.problem[1] if artifact.problem else "exists")
                              for artifact in captured.values()]
                if identities != state["files"] or state["result"] is None or state["result"]["revision"] != latest[0]:
                    result = run_project_checks(ledger, workspace, name, latest[0], captured=captured)
                    state.update(result=result, runs=state["runs"] + 1, files=identities)
                    if result["status"] != "verification_failed" or "local_check" not in result["next_task"]:
                        state["watch"] = "finished" if result["status"] == "verified" else "needs_input"
                        break
                    ledger.save_wait(name, state)
                last_metadata = metadata
            sleep(min(state["interval"], max(0, state["deadline"] - time())))

        ledger.save_wait(name, state)
        return watch_summary(name, state)


def watch_summary(name: str, state: dict) -> dict:
    return {**(state["result"] or {"name": name, "external_requests": 0}),
            "watch": state["watch"], "runs": state["runs"]}
