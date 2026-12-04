"""Local, revisioned work from specification to verification."""

from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import time_ns
from typing import Literal

from .development import SECRET, bounded_text, detect_task, normalized, work_name
from .cognition import MemoryEvent, recall
from .discovery import run_discovery, signal_names
from .learning import Comparison, observation, recommendation
from .ledger import Ledger
from .local_checks import CHECK_KINDS, LocalCheck, read_artifact, relative_check_path

Operation = Literal["status", "specify", "plan", "review", "verify", "store_advice"]
REPEATED_FAILURE_THRESHOLD = 3
MAX_ADVICE_CHARS = 2000


@dataclass(frozen=True)
class Requirement:
    behavior: str
    check: str


@dataclass(frozen=True)
class Specification:
    goal: str
    requirements: list[Requirement]
    constraints: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    learning_project: str | None = None


@dataclass(frozen=True)
class WorkItem:
    title: str
    requirements: list[int]
    after: list[int] = field(default_factory=list)
    learning_context: str | None = None
    memory_cues: list[str] = field(default_factory=list)
    local_check: LocalCheck | None = None


@dataclass(frozen=True)
class WorkPlan:
    approach: str
    tasks: list[WorkItem]


@dataclass(frozen=True)
class Verification:
    task: int
    outcome: Literal["passed", "failed"]
    evidence: str
    comparison: Comparison | None = None


@dataclass(frozen=True)
class DelegationAdvice:
    task: int
    requirement: int
    advice: str
    proposed_test: str
    provider: str
    model: str


def note(value: str, limit: int, label: str) -> str:
    if SECRET.search(value):
        raise ValueError("Quita la credencial de la información que vas a guardar.")
    return bounded_text(value, limit, label)


def specification_data(specification: Specification) -> dict:
    if not 1 <= len(specification.requirements) <= 6:
        raise ValueError("Incluye entre uno y seis requisitos con una comprobación observable para cada uno.")
    if len(specification.constraints) > 4 or len(specification.open_questions) > 4:
        raise ValueError("Incluye hasta cuatro restricciones y cuatro preguntas abiertas.")
    data = {
        "goal": note(specification.goal, 400, "El objetivo"),
        "requirements": [
            {"id": index, "behavior": note(item.behavior, 220, "El requisito"),
             "check": note(item.check, 220, "La comprobación")}
            for index, item in enumerate(specification.requirements, 1)
        ],
        "constraints": [note(item, 180, "La restricción") for item in specification.constraints],
        "open_questions": [note(item, 180, "La pregunta") for item in specification.open_questions],
    }
    if specification.learning_project is not None:
        data["learning_project"] = work_name(specification.learning_project)
    return data


def plan_data(plan: WorkPlan, specification: dict) -> dict:
    if specification["open_questions"]:
        raise ValueError("Aclara las preguntas abiertas y actualiza la especificación antes de guardar el plan.")
    if not 1 <= len(plan.tasks) <= 10:
        raise ValueError("Incluye entre una y diez tareas ordenadas.")
    requirement_ids = {item["id"] for item in specification["requirements"]}
    tasks = []
    for index, item in enumerate(plan.tasks, 1):
        requirements = sorted(set(item.requirements))
        if not requirements or not set(requirements) <= requirement_ids:
            raise ValueError(f"La tarea {index} debe vincularse a requisitos existentes.")
        after = sorted(set(item.after))
        if any(dependency < 1 or dependency >= index for dependency in after):
            raise ValueError(f"La tarea {index} solo puede depender de tareas anteriores.")
        task = {"id": index, "title": note(item.title, 180, "La tarea"),
                "requirements": requirements, "after": after}
        if item.learning_context is not None:
            task["learning_context"] = work_name(item.learning_context)
        if item.memory_cues:
            task["memory_cues"] = signal_names(item.memory_cues)
        if item.local_check is not None:
            check = item.local_check
            if check.kind not in CHECK_KINDS:
                raise ValueError("Selecciona una comprobación de archivo admitida.")
            if (check.kind == "contains_text") != (check.text is not None):
                raise ValueError("Indica el texto esperado únicamente en una comprobación contains_text.")
            path = relative_check_path(note(check.path, 200, "La ruta del archivo"))
            task["local_check"] = {"kind": check.kind, "path": path.as_posix()}
            if check.text is not None:
                task["local_check"]["text"] = note(check.text, 180, "El texto esperado")
        tasks.append(task)
    return {"approach": note(plan.approach, 600, "El enfoque técnico"), "tasks": tasks}


def coverage(snapshot: dict) -> list[dict]:
    tasks = snapshot["plan"]["tasks"] if snapshot["plan"] else []
    return [
        {"requirement": item["id"], "check": item["check"],
         "tasks": [task["id"] for task in tasks if item["id"] in task["requirements"]]}
        for item in snapshot["specification"]["requirements"]
    ]


def is_passed(results: dict, task: int) -> bool:
    return results.get(str(task), {}).get("outcome") == "passed"


def dependency_ids(tasks: list[dict], task_id: int) -> set[int]:
    ancestors = set(tasks[task_id - 1]["after"])
    for candidate in reversed(tasks[:task_id - 1]):
        if candidate["id"] in ancestors:
            ancestors.update(candidate["after"])
    return ancestors


def verify_task(snapshot: dict, result: Verification, *, artifact_sha256: str | None = None,
                workspace_root: Path | None = None) -> dict:
    plan = snapshot["plan"]
    if not plan or any(not row["tasks"] for row in coverage(snapshot)):
        raise ValueError("Guarda un plan que cubra todos los requisitos antes de registrar resultados.")
    tasks = plan["tasks"]
    if not 1 <= result.task <= len(tasks):
        raise ValueError("El número de tarea debe existir en el plan.")
    task = tasks[result.task - 1]
    results = snapshot["results"]
    if any(not is_passed(results, dependency) for dependency in task["after"]):
        raise ValueError("Verifica primero las tareas de las que depende este paso.")
    if workspace_root is not None:
        if "local_check" in task:
            raise ValueError("Ejecuta agent_check para registrar esta comprobación automática.")
        if result.outcome == "passed":
            for parent in sorted(dependency_ids(tasks, result.task)):
                check = tasks[parent - 1].get("local_check")
                if check is None:
                    continue
                previous_file = results.get(str(parent), {})
                read_content = check["kind"] != "file_exists"
                artifact = read_artifact(workspace_root, check["path"], read_content=read_content)
                if (not is_passed(results, parent) or artifact.problem
                        or (read_content and artifact.digest != previous_file.get("artifact_sha256"))):
                    raise ValueError(f"La versión del archivo de la tarea {parent} requiere una nueva comprobación antes de registrar la decisión.")
    evidence = {"outcome": result.outcome, "evidence": note(result.evidence, 400, "El resultado observado")}
    if artifact_sha256 is not None:
        evidence["artifact_sha256"] = artifact_sha256
    previous = results.get(str(result.task), {})
    if result.comparison is not None:
        evidence["comparison"] = asdict(result.comparison)
    if all(previous.get(key) == evidence.get(key) for key in ("outcome", "evidence", "artifact_sha256")):
        if evidence == previous or result.comparison is None:
            return snapshot
        return {**snapshot, "results": {**results, str(result.task): evidence}}
    # Subsequent tasks can depend on evidence that just changed.
    affected = {result.task}
    for item in tasks[result.task:]:
        if affected.intersection(item["after"]):
            affected.add(item["id"])
    task_id = str(result.task)
    updated = {key: value for key, value in results.items() if int(key) not in affected}
    updated[task_id] = evidence
    previous_failures = snapshot.get("failure_counts", {})
    counts = {key: value for key, value in previous_failures.items() if int(key) not in affected}
    if result.outcome == "failed":
        already_failed = results.get(task_id, {}).get("outcome") == "failed"
        counts[task_id] = previous_failures.get(task_id, int(already_failed)) + 1
    previous_outcome = results.get(task_id, {}).get("outcome")
    transition = (
        "regression" if previous_outcome == "passed" and result.outcome == "failed"
        else "fixed" if previous_outcome == "failed" and result.outcome == "passed"
        else None
    )
    recheck = sorted(task for task in affected - {result.task} if is_passed(results, task))
    changes = {"task": result.task, "change": transition, "recheck": recheck} if transition or recheck else None
    return {**snapshot, "results": updated, "failure_counts": counts, "verification_changes": changes}


def store_delegation_advice(snapshot: dict, advice: DelegationAdvice) -> dict:
    """Store delegation advice idempotently in the workflow snapshot."""
    advice_data = asdict(advice)
    advice_data["advice"] = note(advice_data["advice"], MAX_ADVICE_CHARS, "El consejo")
    advice_data["proposed_test"] = note(advice_data["proposed_test"], MAX_ADVICE_CHARS, "La prueba propuesta")
    existing = snapshot.get("delegation_advice", {})
    key = f"{advice.task}:{advice.requirement}"
    if existing.get(key) == advice_data:
        return snapshot
    updated_advice = {**existing, key: advice_data}
    return {**snapshot, "delegation_advice": updated_advice}


def suggest_delegation(snapshot: dict, task: dict) -> dict | None:
    failures = snapshot.get("failure_counts", {}).get(str(task["id"]), 0)
    requirements = task["requirements"]
    if failures >= REPEATED_FAILURE_THRESHOLD:
        reason = "repeated_failures"
        message = "La comprobación falló varias veces. Puedes pedir una segunda opinión sobre esta tarea."
    else:
        behaviors = [item["behavior"] for item in snapshot["specification"]["requirements"]
                     if item["id"] in requirements]
        if detect_task(normalized(" ".join([task["title"], *behaviors]))) != "general":
            return None
        reason = "outside_guide"
        message = "La guía local es general para esta tarea. Puedes pedir una segunda opinión técnica."
    return {"task": task["id"], "requirements": requirements, "reason": reason, "message": message}


def learning_context(snapshot: dict, task: dict) -> str:
    if "learning_context" in task:
        return task["learning_context"]
    specification = snapshot["specification"]
    terms = [task["title"], specification["goal"]]
    terms.extend(item["check"] for item in specification["requirements"] if item["id"] in task["requirements"])
    return detect_task(normalized(" ".join(terms)))


def with_learning(ledger: Ledger, response: dict, snapshot: dict) -> dict:
    project = snapshot["specification"].get("learning_project")
    task = response.get("next_task")
    if project and task:
        context = learning_context(snapshot, task)
        with ledger.connect() as db:
            advice = recommendation(db, project, context)
            discovery = run_discovery(db, project, context, [], None)
            memory = recall(db, project, context, task["memory_cues"]) if task.get("memory_cues") else {}
        response["learning"] = advice
        if advice["status"] == "adapted":
            response["next_step"] = advice["step"]
        if discovery.get("active"):
            response["discovered_diagnostic"] = discovery["active"]["policy"]
        if memory.get("episodes") or memory.get("analogies"):
            response["associative_memory"] = {key: memory[key] for key in ("predictions", "analogies", "next_test")}
    return response


def report(name: str, revision: int, snapshot: dict, operation: Operation, details: bool) -> dict:
    spec, plan, results = snapshot["specification"], snapshot["plan"], snapshot["results"]
    mapping = coverage(snapshot) if plan or operation == "review" else []
    uncovered = [row["requirement"] for row in mapping if not row["tasks"]]
    response = {"name": name, "revision": revision, "goal": spec["goal"], "external_requests": 0}
    if changes := snapshot.get("verification_changes"):
        response["verification_changes"] = changes
    if spec["open_questions"]:
        response.update(status="clarify", questions=spec["open_questions"],
                        next_step="Aclara estas preguntas y actualiza la especificación.")
    elif not plan:
        response.update(status="specify_complete", next_step="Guarda el enfoque y las tareas del plan.")
    elif uncovered:
        response.update(status="review_needed", uncovered_requirements=uncovered,
                        next_step="Vincula una tarea a cada requisito que falta.")
    else:
        tasks = plan["tasks"]
        pending = next((task for task in tasks if not is_passed(results, task["id"])), None)
        response.update(verified=sum(is_passed(results, task["id"]) for task in tasks), total_tasks=len(tasks))
        if pending is None:
            response.update(status="verified", next_step="Revisa el resultado con el usuario.")
        else:
            prior = results.get(str(pending["id"]))
            response.update(status="verification_failed" if prior else "ready",
                            next_task=pending, checks=[row["check"] for row in mapping
                                                       if row["requirement"] in pending["requirements"]])
            if prior:
                response["last_result"] = prior
            if operation == "status" and (suggestion := suggest_delegation(snapshot, pending)):
                response["delegation_suggestion"] = suggestion
            # Include delegation advice for the pending task if available
            advice_map = snapshot.get("delegation_advice", {})
            for key, adv in advice_map.items():
                task_id_str, req_id_str = key.split(":", 1)
                if int(task_id_str) == pending["id"] and int(req_id_str) in pending["requirements"]:
                    response["delegation_advice"] = adv
                    break
    if operation == "review":
        response["coverage"] = mapping
    if details:
        response["workflow"] = snapshot
    return response


def project_workflow(
    ledger: Ledger, name: str, operation: Operation = "status", revision: int | None = None,
    specification: Specification | None = None, plan: WorkPlan | None = None,
    result: Verification | None = None, details: bool = False, *, advice: DelegationAdvice | None = None,
    artifact_sha256: str | None = None, workspace_root: Path | None = None,
) -> dict:
    name = work_name(name)
    payloads = {key for key, value in (("specify", specification), ("plan", plan), ("verify", result), ("store_advice", advice))
                if value is not None}
    reading = operation in {"status", "review"}
    if payloads != (set() if reading else {operation}):
        raise ValueError("Envía solo los datos de la operación elegida.")
    if revision is not None and revision < (1 if reading else 0):
        raise ValueError("Indica un número de revisión válido.")
    saved = ledger.load_workflow(name, revision if reading else None)
    if reading and saved is None:
        return {"name": name, "status": "missing", "external_requests": 0}
    current, snapshot = saved if saved else (0, {})
    if reading:
        return with_learning(ledger, report(name, current, snapshot, operation, details), snapshot)

    if revision != current and not (revision is None and current == 0):
        raise ValueError("Consulta el estado actual de la tarea y usa la revisión que devuelve.")
    observed = None
    memory_event = None
    if specification is not None:
        data = specification_data(specification)
        old_spec = snapshot.get("specification", {})
        unchanged_definition = all(data[key] == old_spec.get(key)
                                   for key in ("goal", "requirements", "constraints", "open_questions"))
        updated = ({**snapshot, "specification": data} if unchanged_definition else
                   {"specification": data, "plan": None, "results": {}})
    elif not saved:
        raise ValueError("Guarda la especificación antes de planear o verificar.")
    elif plan is not None:
        data = plan_data(plan, snapshot["specification"])
        updated = snapshot if snapshot["plan"] == data else {
            **snapshot, "plan": data, "results": {}, "failure_counts": {}, "verification_changes": None,
        }
        if updated is not snapshot and snapshot["specification"].get("learning_project"):
            updated["planned_ns"] = time_ns()
    elif advice is not None:
        updated = store_delegation_advice(snapshot, advice)
    else:
        updated = verify_task(snapshot, result, artifact_sha256=artifact_sha256, workspace_root=workspace_root)
        project = snapshot["specification"].get("learning_project")
        task = snapshot["plan"]["tasks"][result.task - 1]
        prior = snapshot["results"].get(str(result.task), {}).get("outcome")
        if project and prior != result.outcome:
            memory_event = MemoryEvent(project, learning_context(snapshot, task), f"{name}/{current + 1}/{result.task}",
                                       task.get("memory_cues", []), {"verificacion-paso": result.outcome == "passed"})
        if result.comparison is not None:
            if not project:
                raise ValueError("Indica un proyecto de aprendizaje en la especificación antes de comparar estrategias.")
            observed = observation(project, learning_context(snapshot, task), result.outcome, result.comparison,
                                   snapshot.get("planned_ns", 0))

    if updated != snapshot:
        if not ledger.append_workflow(name, current, updated, observed=observed, memory_event=memory_event):
            raise ValueError("Otra sesión actualizó esta tarea. Consulta el estado actual y vuelve a intentarlo.")
        current += 1
    return with_learning(ledger, report(name, current, updated, operation, details), updated)


def get_delegation_scope(snapshot: dict, task_id: int, requirement_id: int, evidence: str | None = None) -> dict:
    """Build the preview from the workflow value of a detailed status report."""
    if "plan" not in snapshot:
        raise ValueError("Pasa el estado interno disponible en resultado['workflow'].")
    plan = snapshot["plan"]
    if not plan:
        raise ValueError("El flujo no tiene un plan guardado.")

    tasks = plan["tasks"]
    if not (1 <= task_id <= len(tasks)):
        raise ValueError(f"La tarea {task_id} no existe en el plan.")

    task = tasks[task_id - 1]
    if requirement_id not in task["requirements"]:
        raise ValueError(f"El requisito {requirement_id} no está vinculado a la tarea {task_id}.")

    spec = snapshot["specification"]
    requirement = next(item for item in spec["requirements"] if item["id"] == requirement_id)

    return {
        "goal": note(spec["goal"], 400, "El objetivo"),
        "requirement": note(requirement["behavior"], 220, "El requisito"),
        "evidence": note(evidence or "Sin evidencia previa", 400, "La evidencia"),
    }

