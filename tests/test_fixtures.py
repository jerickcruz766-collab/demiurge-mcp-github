"""Tests for the fixture registry, holdout split and deterministic scoring (spec 002, T102)."""

import json
import tempfile
import unittest
from pathlib import Path

from demiurge.fixtures import (
    Evaluation,
    Fixture,
    FixtureCase,
    evaluate_candidate,
    holdout_split,
    load_fixtures,
    register_fixture,
    save_fixtures,
)


def case(name: str, *, expected: float = 0.5, observed: float = 0.5, payload: dict | None = None) -> FixtureCase:
    return FixtureCase(name=name, expected=expected, observed=observed, payload=payload or {})


def compaction_fixture(*, holdout: bool = True) -> Fixture:
    cases = (
        case("caso-uno", expected=1.0, observed=1.0, payload={"checks": [
            {"kind": "contains_text", "text": "decisión"},
            {"kind": "json_object"},
        ]}),
        case("caso-dos", expected=1.0, observed=1.0, payload={"checks": [
            {"kind": "contains_text", "text": "pendiente"},
        ]}),
    )
    return register_fixture("compaction_prompt", "general", cases, fixture_id="compaction-demo", holdout=holdout)


def compaction_candidate(good: bool) -> dict:
    if good:
        return {"outputs": {
            "caso-uno": json.dumps({"decisión": "continuar"}, ensure_ascii=False),
            "caso-dos": "Queda una tarea pendiente.",
        }}
    return {"outputs": {"caso-uno": "sin datos", "caso-dos": "sin datos"}}


def diagnostic_fixture() -> Fixture:
    checks = {
        "visual": {"passed": True, "cost": 3},
        "teclado": {"passed": False, "cost": 2},
    }
    cases = (
        case("diagnostico-a", payload={"signals": [], "checks": checks, "max_cost": 5}),
        case("diagnostico-b", payload={"signals": [], "checks": checks, "max_cost": 5}),
        case("diagnostico-c", payload={"signals": [], "checks": checks, "max_cost": 5}),
    )
    return register_fixture("diagnostic_policy", "checks", cases, fixture_id="diagnostico-demo", holdout=True)


def verification_fixture() -> Fixture:
    cases = (
        case("fallo-uno", expected=0.0, payload={
            "content": "respuesta incompleta", "expected_outcome": "failed", "max_cost": 10,
        }),
        case("fallo-dos", expected=0.0, payload={
            "content": "otra respuesta", "expected_outcome": "failed", "max_cost": 10,
        }),
        case("sano", expected=1.0, payload={
            "content": "texto con la marca esperada", "expected_outcome": "passed", "max_cost": 10,
        }),
    )
    return register_fixture("verification_strategy", "web", cases, fixture_id="verificacion-demo", holdout=True)


def split_cases(prefix: str, count: int, **payload) -> tuple[FixtureCase, ...]:
    return tuple(
        case(f"{prefix}-{number}", expected=0.9, observed=0.9, payload=dict(payload))
        for number in range(count)
    )


class FixtureRegistryTests(unittest.TestCase):
    def test_registration_is_stable_and_order_independent(self):
        first = register_fixture("compaction_prompt", "general", split_cases("a", 2), holdout=True)
        second = register_fixture(
            "compaction_prompt", "general", tuple(reversed(split_cases("a", 2))), holdout=True,
        )
        self.assertEqual(first.digest, second.digest)
        self.assertEqual(first.scores_digest, second.scores_digest)
        self.assertEqual(first.digest, register_fixture(
            "compaction_prompt", "general", split_cases("a", 2), holdout=True,
        ).digest)
        changed = register_fixture(
            "compaction_prompt", "general",
            (case("a-0", observed=0.1), case("a-1", observed=0.9)),
            holdout=True,
        )
        self.assertNotEqual(first.scores_digest, changed.scores_digest)
        self.assertEqual(len(first.digest), 64)

    def test_registry_roundtrip_verifies_digests(self):
        fixture = diagnostic_fixture()
        registry = {fixture.id: fixture}
        with tempfile.TemporaryDirectory() as directory:
            path = save_fixtures(Path(directory) / "fixtures.json", registry)
            loaded = load_fixtures(path)
            self.assertEqual(list(loaded), [fixture.id])
            self.assertEqual(loaded[fixture.id].digest, fixture.digest)
            self.assertEqual(loaded[fixture.id].scores(), fixture.scores())
            data = json.loads(path.read_text(encoding="utf-8"))
            data["fixtures"][0]["categories"] = ["manipulado"]
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest"):
                load_fixtures(path)
            data["fixtures"][0].pop("categories")
            data["fixtures"][0]["digest"] = "0" * 64
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest"):
                load_fixtures(path)

    def test_duplicate_id_with_other_content_fails_loudly(self):
        registry: dict[str, Fixture] = {}
        register_fixture("diagnostic_policy", "checks", split_cases("dup", 2),
                         fixture_id="repetida", registry=registry)
        with self.assertRaisesRegex(ValueError, "ya existe"):
            register_fixture("diagnostic_policy", "checks", split_cases("dup", 3),
                             fixture_id="repetida", registry=registry)

    def test_invalid_inputs_fail_loudly(self):
        with self.assertRaisesRegex(ValueError, "tipo de artefacto"):
            register_fixture("modelo", "general", split_cases("x", 2))
        with self.assertRaisesRegex(ValueError, "al menos un caso"):
            register_fixture("compaction_prompt", "general", ())
        with self.assertRaisesRegex(ValueError, "entre 0 y 1"):
            register_fixture("compaction_prompt", "general", (case("x", observed=1.5),))
        with self.assertRaisesRegex(ValueError, "nombres de los casos"):
            register_fixture("compaction_prompt", "general", (case("x"), case("x")))


class HoldoutSplitTests(unittest.TestCase):
    def test_split_keeps_holdout_cases_out_of_the_seen_set(self):
        seen = register_fixture(
            "diagnostic_policy", "checks", split_cases("visto", 6),
            fixture_id="vistos", holdout=False,
        )
        held = register_fixture(
            "diagnostic_policy", "checks", split_cases("oculto", 3),
            fixture_id="ocultos", holdout=True,
        )
        split = holdout_split((seen, held))
        self.assertEqual(len(split.seen), 6)
        self.assertEqual(len(split.holdout), 3)
        self.assertEqual({item.name for item in split.seen} & {item.name for item in split.holdout}, set())
        self.assertNotEqual(split.seen_digest, split.holdout_digest)
        self.assertEqual(split.as_dict()["holdout"], ["oculto-0", "oculto-1", "oculto-2"])

    def test_split_rejects_wrong_sizes_and_mixed_artifacts(self):
        six = register_fixture("diagnostic_policy", "checks", split_cases("s", 6), holdout=False)
        two = register_fixture("diagnostic_policy", "checks", split_cases("h", 2), holdout=True)
        with self.assertRaisesRegex(ValueError, "3 casos holdout"):
            holdout_split((six, two))
        other = register_fixture("compaction_prompt", "checks", split_cases("o", 3), holdout=True)
        with self.assertRaisesRegex(ValueError, "mismo tipo de artefacto"):
            holdout_split((six, other))
        with self.assertRaisesRegex(ValueError, "casos vistos"):
            holdout_split((two,))


class FixtureScoringTests(unittest.TestCase):
    def test_compaction_prompt_scores_against_fixture_checks(self):
        fixture = compaction_fixture()
        good = evaluate_candidate(compaction_candidate(True), fixture)
        bad = evaluate_candidate(compaction_candidate(False), fixture)
        self.assertIsInstance(good, Evaluation)
        self.assertAlmostEqual(good.score, 1.0)
        self.assertAlmostEqual(bad.score, 0.0)
        self.assertGreater(good.score, bad.score)
        self.assertEqual(good.scores, {fixture.category: [1.0, 1.0]})
        self.assertEqual(len(good.digest), 64)

    def test_diagnostic_policy_prefers_the_cheaper_order(self):
        fixture = diagnostic_fixture()
        cheap = evaluate_candidate({"order": ["teclado", "visual"]}, fixture)
        expensive = evaluate_candidate({"order": ["visual", "teclado"]}, fixture)
        self.assertAlmostEqual(cheap.score, 0.6)
        self.assertAlmostEqual(expensive.score, 0.0)
        self.assertGreater(cheap.score, expensive.score)
        self.assertEqual(expensive.cases[0].evidence, "coste 5/5.")

    def test_verification_strategy_recalls_failures_and_penalises_cost(self):
        fixture = verification_fixture()
        cheap = evaluate_candidate({
            "checks": [{"kind": "contains_text", "text": "zzz"}],
            "cost": 1,
        }, fixture)
        expensive = evaluate_candidate({
            "checks": [
                {"kind": "contains_text", "text": "zzz"},
                {"kind": "json_object"},
                {"kind": "contains_text", "text": "yyy"},
            ],
            "cost": 10,
        }, fixture)
        self.assertAlmostEqual(cheap.score, 0.9)
        self.assertAlmostEqual(expensive.score, 0.0)
        self.assertGreater(cheap.score, expensive.score)

    def test_worse_candidate_always_scores_lower(self):
        for fixture, good, bad in (
            (compaction_fixture(), compaction_candidate(True), compaction_candidate(False)),
            (diagnostic_fixture(), {"order": ["teclado", "visual"]}, {"order": ["visual", "teclado"]}),
            (verification_fixture(),
             {"checks": [{"kind": "contains_text", "text": "zzz"}], "cost": 1},
             {"checks": [{"kind": "json_object"}], "cost": 10}),
        ):
            self.assertGreater(evaluate_candidate(good, fixture).score,
                               evaluate_candidate(bad, fixture).score)

    def test_non_holdout_fixture_requires_explicit_cases(self):
        fixture = compaction_fixture(holdout=False)
        with self.assertRaisesRegex(ValueError, "holdout"):
            evaluate_candidate(compaction_candidate(True), fixture)
        explicit = evaluate_candidate(compaction_candidate(True), fixture, cases=fixture.cases)
        self.assertAlmostEqual(explicit.score, 1.0)

    def test_unknown_cases_fail_loudly(self):
        fixture = compaction_fixture()
        with self.assertRaisesRegex(ValueError, "no pertenecen"):
            evaluate_candidate(compaction_candidate(True), fixture, cases=(case("ajeno"),))


if __name__ == "__main__":
    unittest.main()
