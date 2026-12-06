"""Tests del adaptador IA³ opcional (spec 002, T110) y su gate en holdout.

NumPy es opcional: si no está instalado, las pruebas del shim se marcan como skip y solo se
verifica que el módulo importa y que el mensaje de instalación es claro.
"""

import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demiurge import adapters
from demiurge.acceptance import digest as scores_digest
from demiurge.adapter_gate import accept_adapter, assess_adapter, score_base, score_pairs
from demiurge.adapters import (
    ADAPTER_VERSION,
    IA3Adapter,
    adapter_directory,
    apply,
    digest,
    fit,
    load,
    save,
)

try:
    import numpy  # noqa: F401
except ImportError:  # pragma: no cover - depende del entorno
    numpy_available = False
else:
    numpy_available = True

requires_numpy = unittest.skipUnless(
    numpy_available, "NumPy no está instalado; instala el extra 'adapters' para probar el shim."
)


def separable_pairs(count=8):
    """Tarea separable: el canal 1 sólo lleva señal en los casos positivos."""
    pairs = []
    for _ in range(count // 2):
        pairs.append({"activations": {"capa": [0.6, 0.9]}, "label": 1})
        pairs.append({"activations": {"capa": [0.6, 0.0]}, "label": -1})
    return pairs


def holdout_pairs(count=6, target=0.0):
    return [
        {"activations": {"capa": [1.0]}, "target": target, "category": "holdout"}
        for _ in range(count)
    ]


class ImportDegradationTests(unittest.TestCase):
    def _restore(self):
        # Reload OUTSIDE the sys.modules patch, so numpy is importable again for later tests.
        importlib.reload(adapters)

    def test_module_imports_without_numpy_and_explains_the_extra(self):
        with patch.dict(sys.modules, {"numpy": None}):
            module = importlib.reload(adapters)
            adapter = module.IA3Adapter.create("modelo", "r1", {"capa": 2})
            self.assertEqual(adapter.scales, {"capa": [1.0, 1.0]})
            with self.assertRaises(ImportError) as caught:
                module.fit(adapter, separable_pairs(2))
            message = str(caught.exception)
            self.assertIn("adapters", message)
            self.assertIn("pip install", message)
            self.assertIsInstance(caught.exception, module.MissingDependencyError)
        self.addCleanup(self._restore)

    def test_save_and_load_do_not_need_numpy(self):
        with patch.dict(sys.modules, {"numpy": None}):
            module = importlib.reload(adapters)
            with tempfile.TemporaryDirectory() as tmp:
                adapter = module.IA3Adapter.create("modelo", "r1", {"capa": 2})
                directory = module.save(adapter, Path(tmp) / "sidecar")
                restored = module.load(directory)
                self.assertEqual(restored.scales, adapter.scales)
        self.addCleanup(self._restore)


class AdapterConstructionTests(unittest.TestCase):
    def test_create_initializes_every_scale_to_one(self):
        adapter = IA3Adapter.create("qwen-local", "run-1", {"atencion": 3, "mlp": 2}, seed=7)
        self.assertEqual(adapter.seed, 7)
        self.assertEqual(adapter.scales, {"atencion": [1.0] * 3, "mlp": [1.0] * 2})

    def test_invalid_values_raise_value_error_in_spanish(self):
        cases = [
            (lambda: IA3Adapter.create("", "r1", {"capa": 1}), "model_id"),
            (lambda: IA3Adapter.create("modelo", "r con espacio", {"capa": 1}), "run_id"),
            (lambda: IA3Adapter.create("modelo", "r1", {}), "al menos una capa"),
            (lambda: IA3Adapter.create("modelo", "r1", {"capa": 0}), "entero positivo"),
            (lambda: IA3Adapter.create("modelo", "r1", {"capa": 1}, seed="x"), "seed"),
            (lambda: IA3Adapter("m", "r", {"capa": [0.0]}), "positivas"),
            (lambda: IA3Adapter("m", "r", {"capa": []}), "vacío"),
            (lambda: IA3Adapter("m", "r", {"capa": ["alto"]}), "finitos"),
        ]
        for build, fragment in cases:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ValueError) as caught:
                    build()
                self.assertIn(fragment, str(caught.exception))

    def test_adapter_digest_is_stable_and_changes_with_scales(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 2})
        self.assertEqual(digest(adapter), digest(adapter.copy()))
        adapter.scales["capa"][0] = 1.5
        self.assertNotEqual(digest(adapter), digest(IA3Adapter.create("modelo", "r1", {"capa": 2})))


@requires_numpy
class FitTests(unittest.TestCase):
    def test_fit_improves_a_separable_task(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 2})
        pairs = separable_pairs(8)
        # La base identidad sólo acierta el canal 1 en los casos positivos.
        self.assertAlmostEqual(adapter.scales["capa"][1], 1.0)
        trained = fit(adapter, pairs, step=0.05, passes=12)
        # La escala del canal con señal sube y la del canal neutro no se mueve.
        self.assertGreater(trained.scales["capa"][1], 1.0)
        self.assertAlmostEqual(trained.scales["capa"][0], 1.0)
        # El adaptador original no se muta (los pesos base y el artefacto quedan intactos).
        self.assertEqual(adapter.scales["capa"], [1.0, 1.0])
        # La escala se acota: nunca supera MAX_SCALE.
        self.assertLessEqual(trained.scales["capa"][1], adapters.MAX_SCALE)
        self.assertGreaterEqual(trained.scales["capa"][1], adapters.MIN_SCALE)

    def test_fit_is_deterministic_with_the_same_seed(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 2}, seed=13)
        pairs = separable_pairs(4)
        first = fit(adapter, pairs)
        second = fit(adapter, pairs)
        self.assertEqual(first.scales, second.scales)

    def test_fit_applies_the_ewc_diagonal_penalty(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 2})
        pairs = separable_pairs(4)
        free = fit(adapter, pairs, passes=20)
        with_fisher = fit(
            adapter,
            pairs,
            passes=20,
            ewc_lambda=1.0,
            fisher={"capa": [0.0, 10.0]},
        )
        # La Fisher grande en el canal 1 frena su crecimiento frente al ajuste libre.
        self.assertLess(with_fisher.scales["capa"][1], free.scales["capa"][1])

    def test_fit_validates_pairs_and_parameters(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 2})
        invalid = [
            ({"pairs": []}, "al menos un par"),
            ({"pairs": [{"activations": {"capa": [1.0, 1.0]}}]}, "label"),
            ({"pairs": [{"activations": {"capa": [1.0, 1.0]}, "label": 0}]}, "-1 o 1"),
            ({"pairs": [{"activations": {"otra": [1.0]}, "label": 1}]}, "capas"),
            ({"pairs": [{"activations": {"capa": [1.0]}, "label": 1}]}, "espera 2"),
            ({"pairs": separable_pairs(2), "step": 0.0}, "paso"),
            ({"pairs": separable_pairs(2), "passes": 0}, "pasadas"),
            ({"pairs": separable_pairs(2), "ewc_lambda": 1.0}, "Fisher"),
        ]
        for kwargs, fragment in invalid:
            with self.subTest(fragment=fragment):
                pairs = kwargs.pop("pairs")
                with self.assertRaises(ValueError) as caught:
                    fit(adapter, pairs, **kwargs)
                self.assertIn(fragment, str(caught.exception))


@requires_numpy
class ApplyTests(unittest.TestCase):
    def test_apply_multiplies_each_layer_by_its_scale(self):
        adapter = IA3Adapter("modelo", "r1", {"capa": [2.0, 0.5]})
        scaled = apply(adapter, {"capa": [1.0, 4.0]})
        self.assertEqual(list(scaled["capa"]), [2.0, 2.0])

    def test_apply_rejects_unknown_or_mismatched_layers(self):
        adapter = IA3Adapter("modelo", "r1", {"capa": [2.0, 0.5]})
        for activations in ({"otra": [1.0, 1.0]}, {"capa": [1.0]}, {"capa": [1.0, 2.0, 3.0]}):
            with self.subTest(activations=activations):
                with self.assertRaises(ValueError) as caught:
                    apply(adapter, activations)
                self.assertIn("capa", str(caught.exception))


class SidecarTests(unittest.TestCase):
    @requires_numpy
    def test_save_and_load_roundtrip_with_meta(self):
        adapter = IA3Adapter.create("qwen-local", "run-1", {"atencion": 2})
        adapter.scales["atencion"] = [1.25, 0.75]
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / "adapters" / "qwen-local" / "run-1"
            saved = save(adapter, sidecar, gate={"accepted": True, "reason": "accepted"})
            self.assertEqual(saved, sidecar)
            meta = __import__("json").loads((sidecar / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["version"], ADAPTER_VERSION)
            self.assertEqual(meta["model_id"], "qwen-local")
            self.assertEqual(meta["run_id"], "run-1")
            self.assertEqual(meta["digest"], digest(adapter))
            self.assertEqual(meta["layers"], {"atencion": 2})
            self.assertTrue(meta["gate"]["accepted"])
            restored = load(sidecar)
            self.assertEqual(restored.scales, adapter.scales)
            self.assertEqual(digest(restored), meta["digest"])
            # Roundtrip exacto también con escalas de precisión completa del entrenamiento.
            trainable = IA3Adapter.create("qwen-local", "run-2", {"capa": 2})
            trained = fit(trainable, separable_pairs(4), passes=7)
            directory = save(trained, Path(tmp) / "entrenado")
            self.assertEqual(load(directory).scales, trained.scales)
            self.assertEqual(digest(load(directory)), digest(trained))

    def test_rollback_is_deleting_the_sidecar(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        with tempfile.TemporaryDirectory() as tmp:
            directory = save(adapter, Path(tmp) / "sidecar")
            self.assertTrue((directory / "adapter.json").is_file())
            for name in ("adapter.json", "meta.json"):
                (directory / name).unlink()
            directory.rmdir()
            with self.assertRaises(ValueError) as caught:
                load(directory)
            self.assertIn("meta.json", str(caught.exception))

    def test_load_rejects_corrupted_digest(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        with tempfile.TemporaryDirectory() as tmp:
            directory = save(adapter, Path(tmp) / "sidecar")
            path = directory / "adapter.json"
            payload = __import__("json").loads(path.read_text(encoding="utf-8"))
            payload["scales"]["capa"] = [2.0]
            path.write_text(__import__("json").dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                load(directory)
            self.assertIn("digest", str(caught.exception))

    def test_missing_meta_or_run_id_collision_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "sidecar"
            directory.mkdir()
            with self.assertRaises(ValueError) as caught:
                load(directory)
            self.assertIn("meta.json", str(caught.exception))

    def test_meta_with_another_run_id_is_rejected(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        with tempfile.TemporaryDirectory() as tmp:
            directory = save(adapter, Path(tmp) / "sidecar")
            path = directory / "adapter.json"
            payload = __import__("json").loads(path.read_text(encoding="utf-8"))
            payload["run_id"] = "r2"
            path.write_text(__import__("json").dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                load(directory)
            self.assertIn("mismo modelo", str(caught.exception))

    def test_adapter_directory_uses_the_documented_home(self):
        home = Path("C:/demostracion/demiurge")
        self.assertEqual(
            adapter_directory("modelo", "run-1", home=home),
            home / "adapters" / "modelo" / "run-1",
        )


@requires_numpy
class GateTests(unittest.TestCase):
    def test_gate_rejects_an_adapter_that_worsens_the_holdout(self):
        base = IA3Adapter.create("modelo", "r1", {"capa": 1})
        # Entrenamiento que empuja la escala muy arriba en un caso donde el target holdout es 0.
        trained = fit(base, [{"activations": {"capa": [1.0]}, "label": 1}] * 5, passes=80)
        pairs = holdout_pairs(6, target=0.0)
        baseline = score_base(pairs)
        candidate = score_pairs(trained, pairs)
        self.assertLess(sum(candidate["holdout"]), sum(baseline["holdout"]))
        self.assertFalse(
            accept_adapter(trained, pairs, baseline_scores=baseline),
            "El gate no puede aceptar un adaptador que empeora el holdout.",
        )
        assessment = assess_adapter(trained, pairs, baseline_scores=baseline)
        self.assertFalse(assessment.accepted)
        self.assertIn(assessment.reason, {"average_below_margin", "not_significant",
                                          "category_below_tolerance"})

    def test_gate_accepts_a_clear_holdout_improvement(self):
        base = IA3Adapter.create("modelo", "r1", {"capa": 1})
        trained = fit(
            base,
            [{"activations": {"capa": [1.0]}, "label": 1}] * 5,
            passes=60,
        )
        pairs = holdout_pairs(6, target=1.0)
        baseline = score_base(pairs)
        self.assertTrue(
            accept_adapter(trained, pairs, baseline_scores=baseline),
            assess_adapter(trained, pairs, baseline_scores=baseline).as_dict(),
        )

    def test_gate_rejects_a_holdout_with_too_few_cases(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        pairs = holdout_pairs(3, target=1.0)
        self.assertFalse(accept_adapter(adapter, pairs))
        assessment = assess_adapter(adapter, pairs)
        self.assertEqual(assessment.reason, "insufficient_evidence")

    def test_gate_rejects_baseline_scores_with_the_wrong_shape(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        pairs = holdout_pairs(6, target=1.0)
        with self.assertRaises(ValueError) as caught:
            accept_adapter(adapter, pairs, baseline_scores={"holdout": [0.5]})
        self.assertIn("tantas puntuaciones", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            accept_adapter(adapter, pairs, baseline_scores={"otra": [0.5] * 6})
        self.assertIn("mismas categorías", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            accept_adapter(adapter, pairs, baseline_scores={"holdout": ["alto"] * 6})
        self.assertIn("números finitos", str(caught.exception))

    def test_holdout_pairs_are_validated(self):
        adapter = IA3Adapter.create("modelo", "r1", {"capa": 1})
        cases = [
            ([], "al menos un par"),
            ([{"activations": {"capa": [1.0]}}], "target"),
            ([{"activations": {"capa": [1.0]}, "target": 2.0}], "entre 0 y 1"),
            ([{"activations": {"otra": [1.0]}, "target": 0.5}], "capas"),
            ([{"activations": {"capa": [1.0]}, "target": 0.5, "category": ""}], "categoría"),
            ([{"activations": {"capa": [1.0]}, "target": 0.5,
               "readout": {"capa": [1.0, 2.0]}}], "no coincide"),
        ]
        for pairs, fragment in cases:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ValueError) as caught:
                    accept_adapter(adapter, pairs)
                self.assertIn(fragment, str(caught.exception))

    def test_gate_can_score_a_multi_category_holdout(self):
        identity = IA3Adapter.create("modelo", "r1", {"capa": 1})
        pairs = [
            {"activations": {"capa": [1.0]}, "target": 0.5, "category": "web"},
            {"activations": {"capa": [0.5]}, "target": 0.5, "category": "design"},
        ]
        # Con la base identidad, candidato y base coinciden caso a caso.
        baseline_assessment = assess_adapter(identity, pairs)
        self.assertEqual(set(baseline_assessment.candidate), {"web", "design"})
        self.assertEqual(
            scores_digest(baseline_assessment.candidate),
            scores_digest(baseline_assessment.baseline),
        )
        self.assertEqual(baseline_assessment.reason, "insufficient_evidence")

        # Un adaptador entrenado cambia las puntuaciones de ambas categorías.
        trained = fit(identity, [{"activations": {"capa": [1.0]}, "label": 1}] * 5, passes=40)
        trained_assessment = assess_adapter(trained, pairs)
        self.assertNotEqual(
            scores_digest(trained_assessment.candidate),
            scores_digest(trained_assessment.baseline),
        )

    def test_accepted_adapter_can_be_deployed_and_rolled_back(self):
        identity = IA3Adapter.create("modelo", "r1", {"capa": 1})
        trained = fit(identity, [{"activations": {"capa": [1.0]}, "label": 1}] * 5, passes=60)
        pairs = holdout_pairs(6, target=1.0)
        assessment = assess_adapter(trained, pairs)
        self.assertTrue(assessment.accepted, assessment.as_dict())
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = adapter_directory("modelo", "r1", home=Path(tmp))
            save(trained, sidecar, gate=assessment.as_dict())
            deployed = load(sidecar)
            self.assertEqual(deployed.scales, trained.scales)
            for name in ("adapter.json", "meta.json"):
                (sidecar / name).unlink()
            self.assertFalse(sidecar.joinpath("adapter.json").exists())

    def test_rejected_adapter_is_not_saved_by_the_gate(self):
        identity = IA3Adapter.create("modelo", "r1", {"capa": 1})
        trained = fit(identity, [{"activations": {"capa": [1.0]}, "label": 1}] * 5, passes=80)
        pairs = holdout_pairs(6, target=0.0)
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = adapter_directory("modelo", "r1", home=Path(tmp))
            self.assertFalse(accept_adapter(trained, pairs))
            self.assertFalse(sidecar.exists())
