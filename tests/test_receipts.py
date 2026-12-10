"""Pure tests for local verification receipts."""

import hashlib
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from demiurge.receipts import (
    INTEGRITY,
    PREDICATE_TYPE,
    RECEIPT_VERSION,
    STATEMENT_TYPE,
    ReceiptError,
    build_receipt,
    canonical,
    export_receipt,
    parse_receipt,
    receipt_id,
    sign_receipt,
    verify_receipt,
    verify_signature,
)

CHECK = {"kind": "file_exists", "version": 1, "pack": "web-v1"}
CREATED = "2026-12-06T00:00:00Z"


def make_receipt(**overrides):
    values = {
        "project": "mi-proyecto",
        "revision": 7,
        "task": 2,
        "requirement": 1,
        "check": CHECK,
        "subject": [{"name": "index.html", "digest": {"sha256": hashlib.sha256(b"<html></html>").hexdigest()}}],
        "result": {"outcome": "passed", "observed": "index.html existe"},
        "procedure": {"command": "demiurge agent-check mi-proyecto", "gate_version": 2},
        "environment": {"os": "Windows", "python": "3.13", "demiurge": "0.1.0b20"},
        "limitations": ["No comprueba el contenido visual"],
        "created_at": CREATED,
    }
    values.update(overrides)
    return build_receipt(**values)


class CanonicalTests(unittest.TestCase):
    def test_canonical_json_is_order_independent(self):
        self.assertEqual(canonical({"b": 1, "a": 2}), canonical({"a": 2, "b": 1}))
        self.assertEqual(canonical({"a": "ñ"}), '{"a":"ñ"}')

    def test_receipt_id_is_stable_and_excludes_signature(self):
        receipt = make_receipt()
        self.assertEqual(receipt["id"], receipt_id(receipt))
        self.assertNotIn("id", json.loads(canonical({key: value for key, value in receipt.items() if key != "id"})))
        signed = sign_receipt(receipt, b"clave-local")
        self.assertEqual(receipt["id"], receipt_id(signed))
        self.assertTrue(verify_signature(signed, b"clave-local"))
        self.assertFalse(verify_signature(signed, b"otra-clave"))


class BuildTests(unittest.TestCase):
    def test_receipt_has_the_expected_envelope(self):
        receipt = make_receipt()
        self.assertEqual(receipt["_type"], STATEMENT_TYPE)
        self.assertEqual(receipt["predicateType"], PREDICATE_TYPE)
        self.assertEqual(receipt["predicate"]["integrity"], INTEGRITY)
        self.assertEqual(receipt["predicate"]["check_pack"]["id"], "web-v1")
        self.assertEqual(len(receipt["id"]), 64)
        self.assertEqual(receipt["predicate"]["revision"], 7)
        self.assertEqual(receipt["predicate"]["result"]["outcome"], "passed")

    def test_check_pack_can_be_committed_explicitly(self):
        receipt = make_receipt(check_pack={
            "id": "web-v1",
            "sha256": "a" * 64,
            "author": "human",
            "committed_at": CREATED,
        })
        self.assertEqual(receipt["predicate"]["check_pack"]["author"], "human")
        self.assertFalse(receipt["predicate"]["result"]["self_evaluated"])

    def test_agent_author_is_self_evaluated(self):
        receipt = make_receipt(check_pack={
            "id": "agent-local",
            "sha256": "b" * 64,
            "author": "agent",
            "committed_at": CREATED,
        })
        self.assertTrue(receipt["predicate"]["result"]["self_evaluated"])

    def test_preregistration_is_optional_and_recorded(self):
        receipt = make_receipt(preregistration={"id": "pre-1", "committed_at": CREATED})
        self.assertEqual(receipt["predicate"]["preregistration"]["id"], "pre-1")
        self.assertNotIn("preregistration", make_receipt()["predicate"])

    def test_failed_outcome_is_a_valid_receipt(self):
        receipt = make_receipt(result={"outcome": "failed", "observed": "index.html no existe"})
        verdict = verify_receipt(receipt, reader=lambda name: None)
        self.assertEqual(verdict["status"], "missing")
        self.assertIn("fallo", " ".join(verdict["reasons"]).lower())

    def test_secrets_and_absolute_paths_are_rejected(self):
        with self.assertRaises(ReceiptError):
            make_receipt(project="sk-" + "a" * 20)
        with self.assertRaises(ReceiptError):
            make_receipt(subject=[{"name": "C:\\secreto.txt", "digest": {"sha256": "c" * 64}}])
        with self.assertRaises(ReceiptError):
            make_receipt(subject=[{"name": "../fuera.txt", "digest": {"sha256": "c" * 64}}])

    def test_replay_requires_a_reason_when_not_deterministic(self):
        with self.assertRaises(ReceiptError):
            make_receipt(replay={"command": "script", "deterministic": False})
        receipt = make_receipt(replay={"command": "script", "deterministic": False, "reason": "depende del entorno"})
        self.assertFalse(receipt["predicate"]["replay"]["deterministic"])


class VerifyTests(unittest.TestCase):
    def test_valid_receipt_roundtrip(self):
        receipt = make_receipt()
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>")
        self.assertEqual(verdict["status"], "valid")
        self.assertEqual(verdict["checked"][0]["status"], "valid")
        self.assertFalse(verdict["self_evaluated"])

    def test_changed_bytes_are_stale(self):
        receipt = make_receipt()
        verdict = verify_receipt(receipt, reader=lambda name: b"<html>otro</html>")
        self.assertEqual(verdict["status"], "stale")
        self.assertEqual(verdict["checked"][0]["status"], "stale")

    def test_missing_file_is_missing(self):
        receipt = make_receipt()
        verdict = verify_receipt(receipt, reader=lambda name: None)
        self.assertEqual(verdict["status"], "missing")

    def test_tampered_json_is_detected(self):
        receipt = make_receipt()
        receipt["predicate"]["result"]["observed"] = "cambiado"
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>")
        self.assertEqual(verdict["status"], "tampered")

    def test_unknown_check_is_unsupported(self):
        receipt = make_receipt(check={"kind": "no_existe", "version": 1})
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>")
        self.assertEqual(verdict["status"], "unsupported")

    def test_unknown_gate_is_unsupported(self):
        receipt = make_receipt(procedure={"command": "x", "gate_version": 999})
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>")
        self.assertEqual(verdict["status"], "unsupported")

    def test_expired_receipt_is_stale(self):
        receipt = make_receipt(valid_until="2026-12-05T00:00:00Z")
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>",
                                 now=datetime(2026, 12, 6, tzinfo=timezone.utc))
        self.assertEqual(verdict["status"], "stale")
        self.assertIn("caducado", " ".join(verdict["reasons"]).lower())

    def test_self_evaluated_is_valid_but_flagged(self):
        receipt = make_receipt(check_pack={
            "id": "agent-local",
            "sha256": "d" * 64,
            "author": "agent",
            "committed_at": CREATED,
        })
        verdict = verify_receipt(receipt, reader=lambda name: b"<html></html>")
        self.assertEqual(verdict["status"], "valid")
        self.assertTrue(verdict["self_evaluated"])
        self.assertIn("autoevaluación", " ".join(verdict["reasons"]).lower())

    def test_root_reader_works_with_a_real_file(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.html").write_bytes(b"<html></html>")
            receipt = make_receipt()
            verdict = verify_receipt(receipt, root=root)
            self.assertEqual(verdict["status"], "valid")

    def test_hmac_mismatch_is_tampered(self):
        signed = sign_receipt(make_receipt(), b"clave-local")
        verdict = verify_receipt(signed, reader=lambda name: b"<html></html>", hmac_key=b"otra-clave")
        self.assertEqual(verdict["status"], "tampered")


class ExportTests(unittest.TestCase):
    def test_export_keeps_names_by_default(self):
        exported = export_receipt(make_receipt())
        self.assertEqual(exported["subject"][0]["name"], "index.html")

    def test_export_can_remove_names_and_commands(self):
        receipt = make_receipt(evidence={"fixture_digest": "e" * 64})
        exported = export_receipt(receipt, include_names=False)
        self.assertEqual(exported["predicate"]["project"], "proyecto")
        self.assertEqual(exported["predicate"]["requirement"], "requisito")
        self.assertIsNone(exported["predicate"]["procedure"]["command"])
        self.assertEqual(exported["predicate"]["evidence"], {})
        self.assertEqual(exported["subject"][0]["name"], "archivo-1")
        self.assertNotIn("index.html", json.dumps(exported))

    def test_parse_rejects_invalid_json(self):
        with self.assertRaises(ReceiptError):
            parse_receipt("{no es json")
        with self.assertRaises(ReceiptError):
            parse_receipt("[]")

    def test_version_constant(self):
        self.assertEqual(RECEIPT_VERSION, 1)


if __name__ == "__main__":
    unittest.main()
