"""Local, portable verification receipts.

A receipt is a small in-toto-shaped statement: a subject (files and SHA-256
digests), a verification predicate (check, pack, procedure, result, evidence,
limits) and an id derived from the canonical JSON. It never stores file contents,
credentials or absolute paths. Verification is deterministic and does not use
the network.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .acceptance import GATE_VERSION

RECEIPT_VERSION = 1
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://demiurge.dev/verification/v1"
INTEGRITY = "sha256-integrity-only"
OUTCOMES = ("passed", "failed")
MAX_SUBJECTS = 20

Reader = Callable[[str], bytes | None]


class ReceiptError(ValueError):
    """Raised when a receipt or one of its fields is invalid."""


def canonical(value: object) -> str:
    """Stable JSON used for ids and signatures."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_json(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _unsigned(receipt: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in receipt.items() if key not in ("id", "signature")}


def receipt_id(receipt: dict[str, object]) -> str:
    if not isinstance(receipt, dict):
        raise ReceiptError("El recibo debe ser un objeto JSON.")
    return digest_json(_unsigned(receipt))


def _text(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str):
        raise ReceiptError(f"{field} debe ser texto.")
    value = value.strip()
    if not 1 <= len(value) <= limit:
        raise ReceiptError(f"{field} debe tener entre 1 y {limit} caracteres.")
    from .development import SECRET

    if SECRET.search(value):
        raise ReceiptError(f"Quita la credencial de {field.lower()}.")
    return value


def _optional_text(value: object, limit: int, field: str) -> str | None:
    if value is None:
        return None
    return _text(value, limit, field)


def _relative_name(value: object) -> str:
    from .local_checks import relative_check_path

    name = _text(value, 200, "El nombre del archivo")
    try:
        return relative_check_path(name).as_posix()
    except ValueError as error:
        raise ReceiptError(str(error)) from None


def _sha256(value: object) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ReceiptError("El digest SHA-256 debe tener 64 caracteres hexadecimales.")
    try:
        int(value, 16)
    except ValueError:
        raise ReceiptError("El digest SHA-256 debe ser hexadecimal.") from None
    return value.lower()


def _iso(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReceiptError(f"{field} debe ser una fecha ISO-8601.")
    raw = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ReceiptError(f"{field} debe ser una fecha ISO-8601.") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _subject(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SUBJECTS:
        raise ReceiptError(f"Incluye entre uno y {MAX_SUBJECTS} archivos verificados.")
    result = []
    for item in value:
        if not isinstance(item, dict):
            raise ReceiptError("Cada archivo verificado debe ser un objeto.")
        name = _relative_name(item.get("name"))
        digest = item.get("digest")
        if not isinstance(digest, dict) or "sha256" not in digest:
            raise ReceiptError("Cada archivo verificado necesita digest.sha256.")
        entry: dict[str, object] = {"name": name, "digest": {"sha256": _sha256(digest["sha256"])}}
        if item.get("media_type") is not None:
            entry["media_type"] = _text(item["media_type"], 100, "El tipo de archivo")
        result.append(entry)
    names = [entry["name"] for entry in result]
    if len(set(names)) != len(names):
        raise ReceiptError("No repitas el mismo archivo en el recibo.")
    return result


def _check(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ReceiptError("La comprobación debe ser un objeto.")
    kind = _text(value.get("kind"), 80, "El tipo de comprobación")
    version = value.get("version")
    if not isinstance(version, int) or version < 1:
        raise ReceiptError("La versión de la comprobación debe ser un entero positivo.")
    result: dict[str, object] = {"kind": kind, "version": version}
    if value.get("pack") is not None:
        result["pack"] = _text(value["pack"], 80, "El pack")
    return result


def _check_pack(value: object, check: dict[str, object], created_at: str) -> dict[str, object]:
    if value is None:
        return {
            "id": check.get("pack", "builtin-v1"),
            "sha256": digest_json({"check": check}),
            "author": "template",
            "committed_at": created_at,
        }
    if not isinstance(value, dict):
        raise ReceiptError("El pack debe ser un objeto.")
    author = value.get("author", "template")
    if author not in {"pack", "human", "agent", "template"}:
        raise ReceiptError("El autor del pack debe ser pack, human, agent o template.")
    return {
        "id": _text(value.get("id"), 80, "El id del pack"),
        "sha256": _sha256(value.get("sha256")),
        "author": author,
        "committed_at": _iso(value.get("committed_at"), "La fecha del pack"),
    }


def _preregistration(value: object) -> dict[str, object] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ReceiptError("El pre-registro debe ser un objeto.")
    return {
        "id": _text(value.get("id"), 120, "El id del pre-registro"),
        "committed_at": _iso(value.get("committed_at"), "La fecha del pre-registro"),
    }


def _environment(value: object) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 8:
        raise ReceiptError("El entorno debe ser un objeto con hasta ocho campos.")
    result = {}
    for key, item in value.items():
        name = _text(key, 40, "El campo del entorno")
        result[name] = _text(item, 200, f"El valor de {name}")
    return result


def _limitations(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 8:
        raise ReceiptError("Incluye hasta ocho límites.")
    return [_text(item, 200, "El límite") for item in value]


def _replay(value: object) -> dict[str, object]:
    if value is None:
        return {"command": None, "deterministic": True, "reason": None}
    if not isinstance(value, dict):
        raise ReceiptError("El replay debe ser un objeto.")
    command = _optional_text(value.get("command"), 300, "El comando de replay")
    deterministic = value.get("deterministic", True)
    if not isinstance(deterministic, bool):
        raise ReceiptError("deterministic debe ser verdadero o falso.")
    reason = _optional_text(value.get("reason"), 300, "El motivo del replay")
    if not deterministic and not reason:
        raise ReceiptError("Explica por qué el replay no es determinista.")
    return {"command": command, "deterministic": deterministic, "reason": reason}


def build_receipt(
    *,
    project: str,
    revision: int,
    task: int,
    requirement: int | str,
    check: dict[str, object],
    subject: list[dict[str, object]],
    result: dict[str, object],
    check_pack: dict[str, object] | None = None,
    preregistration: dict[str, object] | None = None,
    procedure: dict[str, object] | None = None,
    environment: dict[str, str] | None = None,
    evidence: dict[str, object] | None = None,
    limitations: list[str] | None = None,
    replay: dict[str, object] | None = None,
    supersedes: str | None = None,
    valid_until: str | None = None,
    created_at: str | None = None,
    self_evaluated: bool | None = None,
) -> dict[str, object]:
    """Build a receipt. The returned object includes its stable ``id``."""
    created = _iso(created_at, "La fecha de creación") if created_at else _utc_now()
    if not isinstance(revision, int) or revision < 1:
        raise ReceiptError("La revisión debe ser un entero positivo.")
    if not isinstance(task, int) or task < 1:
        raise ReceiptError("La tarea debe ser un entero positivo.")
    if not isinstance(requirement, (int, str)):
        raise ReceiptError("El requisito debe ser un número o un texto.")
    if isinstance(requirement, str):
        requirement = _text(requirement, 40, "El requisito")
    if not isinstance(result, dict):
        raise ReceiptError("El resultado debe ser un objeto.")
    outcome = result.get("outcome")
    if outcome not in OUTCOMES:
        raise ReceiptError("El resultado debe ser passed o failed.")
    observed = _text(result.get("observed"), 400, "El resultado observado")
    if "self_evaluated" in result and not isinstance(result["self_evaluated"], bool):
        raise ReceiptError("self_evaluated debe ser verdadero o falso.")
    check_value = _check(check)
    pack = _check_pack(check_pack, check_value, created)
    if self_evaluated is None:
        self_evaluated = pack["author"] == "agent"
    if not isinstance(self_evaluated, bool):
        raise ReceiptError("self_evaluated debe ser verdadero o falso.")
    if evidence is not None and not isinstance(evidence, dict):
        raise ReceiptError("La evidencia debe ser un objeto.")
    evidence_value = {}
    for key, item in (evidence or {}).items():
        if not isinstance(key, str):
            raise ReceiptError("Las claves de evidencia deben ser texto.")
        if isinstance(item, str):
            evidence_value[_text(key, 60, "La clave de evidencia")] = _text(item, 300, "La evidencia")
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            evidence_value[_text(key, 60, "La clave de evidencia")] = item
        else:
            raise ReceiptError("La evidencia solo admite texto o números.")
    if supersedes is not None:
        supersedes = _sha256(supersedes)
    predicate: dict[str, object] = {
        "project": _text(project, 120, "El proyecto"),
        "revision": revision,
        "task": task,
        "requirement": requirement,
        "check": check_value,
        "check_pack": pack,
        "procedure": {
            "command": _optional_text((procedure or {}).get("command"), 300, "El comando"),
            "gate_version": int((procedure or {}).get("gate_version", GATE_VERSION)),
        },
        "environment": _environment(environment),
        "result": {"outcome": outcome, "observed": observed, "self_evaluated": self_evaluated},
        "evidence": evidence_value,
        "limitations": _limitations(limitations),
        "replay": _replay(replay),
        "supersedes": supersedes,
        "valid_until": _iso(valid_until, "La caducidad") if valid_until else None,
        "integrity": INTEGRITY,
        "created_at": created,
    }
    if preregistration is not None:
        predicate["preregistration"] = _preregistration(preregistration)
    receipt: dict[str, object] = {
        "_type": STATEMENT_TYPE,
        "subject": _subject(subject),
        "predicateType": PREDICATE_TYPE,
        "predicate": predicate,
    }
    receipt["id"] = receipt_id(receipt)
    return receipt


def parse_receipt(value: str | bytes | dict[str, object]) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        raise ReceiptError("El recibo no es JSON válido.") from None
    if not isinstance(parsed, dict):
        raise ReceiptError("El recibo debe ser un objeto JSON.")
    return parsed


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _read(root: Path, name: str) -> bytes | None:
    from .local_checks import read_artifact

    artifact = read_artifact(root, name)
    return artifact.data if artifact.problem is None else None


def verify_receipt(
    receipt: dict[str, object] | str | bytes,
    *,
    root: Path | None = None,
    reader: Reader | None = None,
    now: datetime | None = None,
    hmac_key: bytes | None = None,
) -> dict[str, object]:
    """Recalculate a receipt against its subject and return a compact verdict."""
    value = parse_receipt(receipt)
    reasons: list[str] = []
    checked: list[dict[str, object]] = []
    if value.get("_type") != STATEMENT_TYPE or value.get("predicateType") != PREDICATE_TYPE:
        return {"id": value.get("id"), "status": "tampered", "reasons": ["El sobre no corresponde a un recibo."],
                "checked": checked, "self_evaluated": None}
    expected = value.get("id")
    if not isinstance(expected, str) or expected != receipt_id(value):
        return {"id": expected, "status": "tampered", "reasons": ["El id no coincide con el contenido."],
                "checked": checked, "self_evaluated": None}
    predicate = value.get("predicate")
    if not isinstance(predicate, dict):
        return {"id": expected, "status": "tampered", "reasons": ["Falta el predicado."],
                "checked": checked, "self_evaluated": None}
    if predicate.get("integrity") != INTEGRITY:
        return {"id": expected, "status": "tampered", "reasons": ["Falta la declaración de integridad."],
                "checked": checked, "self_evaluated": None}
    if hmac_key is not None and value.get("signature"):
        if not verify_signature(value, hmac_key):
            return {"id": expected, "status": "tampered", "reasons": ["La firma HMAC no coincide."],
                    "checked": checked, "self_evaluated": None}
    check = predicate.get("check")
    if not isinstance(check, dict):
        return {"id": expected, "status": "tampered", "reasons": ["Falta la comprobación."],
                "checked": checked, "self_evaluated": None}
    try:
        from .local_checks import CHECK_KINDS

        if check.get("kind") not in CHECK_KINDS:
            return {"id": expected, "status": "unsupported",
                    "reasons": ["Esta versión no conoce ese tipo de comprobación."],
                    "checked": checked, "self_evaluated": None}
    except ImportError:
        return {"id": expected, "status": "unsupported",
                "reasons": ["No se pudo cargar el catálogo de comprobaciones."],
                "checked": checked, "self_evaluated": None}
    procedure = predicate.get("procedure")
    if not isinstance(procedure, dict) or procedure.get("gate_version") != GATE_VERSION:
        return {"id": expected, "status": "unsupported",
                "reasons": ["Esta versión no conoce esa versión del gate."],
                "checked": checked, "self_evaluated": None}
    subjects = value.get("subject")
    if not isinstance(subjects, list) or not subjects:
        return {"id": expected, "status": "missing", "reasons": ["No hay archivos verificados."],
                "checked": checked, "self_evaluated": None}
    if reader is None and root is not None:
        reader = lambda name: _read(root, name)
    if reader is None:
        return {"id": expected, "status": "unsupported",
                "reasons": ["No hay una raíz para comprobar los bytes."],
                "checked": checked, "self_evaluated": None}
    status = "valid"
    for item in subjects:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return {"id": expected, "status": "tampered", "reasons": ["Un sujeto no es válido."],
                    "checked": checked, "self_evaluated": None}
        name = item["name"]
        expected_digest = item.get("digest", {}).get("sha256") if isinstance(item.get("digest"), dict) else None
        data = reader(name)
        observed = hashlib.sha256(data).hexdigest() if data is not None else None
        entry = {"name": name, "expected": expected_digest, "observed": observed}
        if data is None:
            entry["status"] = "missing"
            status = "missing"
        elif observed != expected_digest:
            entry["status"] = "stale"
            if status == "valid":
                status = "stale"
        else:
            entry["status"] = "valid"
        checked.append(entry)
    valid_until = predicate.get("valid_until")
    if valid_until:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        try:
            expired = current.astimezone(timezone.utc) > _parse_time(valid_until)
        except (TypeError, ValueError):
            return {"id": expected, "status": "tampered",
                    "reasons": ["La caducidad del recibo no es válida."],
                    "checked": checked, "self_evaluated": None}
        if expired:
            reasons.append("El recibo está caducado.")
            if status == "valid":
                status = "stale"
    result = predicate.get("result")
    self_evaluated = result.get("self_evaluated") if isinstance(result, dict) else None
    if self_evaluated:
        reasons.append("El check lo escribió el mismo agente: es una autoevaluación, no un pase independiente.")
    if isinstance(result, dict) and result.get("outcome") == "failed":
        reasons.append("El resultado registrado es un fallo; el recibo conserva la evidencia negativa.")
    return {"id": expected, "status": status, "reasons": reasons, "checked": checked,
            "self_evaluated": bool(self_evaluated)}


def sign_receipt(receipt: dict[str, object], key: bytes) -> dict[str, object]:
    if not isinstance(key, bytes) or not key:
        raise ReceiptError("La clave HMAC debe ser bytes no vacíos.")
    signature = hmac.new(key, canonical(_unsigned(receipt)).encode("utf-8"), hashlib.sha256).hexdigest()
    return {**receipt, "signature": "hmac-sha256:" + signature}


def verify_signature(receipt: dict[str, object], key: bytes) -> bool:
    signature = receipt.get("signature")
    if not isinstance(signature, str) or not signature.startswith("hmac-sha256:"):
        return False
    expected = hmac.new(key, canonical(_unsigned(receipt)).encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature.removeprefix("hmac-sha256:"), expected)


def export_receipt(receipt: dict[str, object], *, include_names: bool = True) -> dict[str, object]:
    """Return a JSON-safe copy without contents, credentials or absolute paths."""
    value = parse_receipt(receipt)
    exported = json.loads(canonical(value))
    if include_names:
        return exported
    predicate = exported.get("predicate")
    if isinstance(predicate, dict):
        predicate["project"] = "proyecto"
        predicate["requirement"] = "requisito"
        predicate["procedure"] = {**(predicate.get("procedure") or {}), "command": None}
        predicate["evidence"] = {}
        result = predicate.get("result")
        if isinstance(result, dict):
            result["observed"] = "resultado observado"
    subjects = exported.get("subject")
    if isinstance(subjects, list):
        for index, item in enumerate(subjects, 1):
            if isinstance(item, dict):
                item["name"] = f"archivo-{index}"
    return exported


__all__ = [
    "INTEGRITY", "MAX_SUBJECTS", "OUTCOMES", "PREDICATE_TYPE", "RECEIPT_VERSION",
    "ReceiptError", "STATEMENT_TYPE", "build_receipt", "canonical", "digest_json",
    "export_receipt", "parse_receipt", "receipt_id", "sign_receipt", "verify_receipt",
    "verify_signature",
]
