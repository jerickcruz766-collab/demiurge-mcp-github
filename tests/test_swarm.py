"""Tests for the neural swarm board and persistence (spec 003, T201-T202)."""

import tempfile
import unittest
from pathlib import Path

from demiurge.ledger import Ledger
from demiurge.swarm import Board, Neuron, ROLE_WEIGHTS, board_id, clip, sigmoid


class NeuronTests(unittest.TestCase):
    def test_new_neuron_starts_at_zero_and_weights_by_role(self):
        neuron = Neuron("revisor", "worker")
        self.assertEqual(neuron.activation, 0.0)
        self.assertEqual(neuron.role, "worker")
        self.assertEqual(neuron.refractory, 0)

    def test_stimulus_decays_and_clips(self):
        neuron = Neuron("revisor")
        neuron.stimulate(1.0)
        self.assertAlmostEqual(neuron.activation, 1.0)  # (1-λ)·0 + 1·1 = 1
        neuron.stimulate(0.0)
        self.assertAlmostEqual(neuron.activation, 0.8)  # decay applies to the previous value
        neuron.stimulate(1.0)
        self.assertLessEqual(neuron.activation, 1.0)

    def test_fire_respects_threshold_refractory_and_halves(self):
        neuron = Neuron("revisor")
        self.assertFalse(neuron.fire())          # below threshold
        neuron.activation = 1.0
        self.assertTrue(neuron.fire())           # fires, halves, cools down
        self.assertAlmostEqual(neuron.activation, 0.5)
        self.assertEqual(neuron.refractory, 1)
        neuron.activation = 1.0
        self.assertFalse(neuron.fire())          # refractory blocks
        self.assertEqual(neuron.refractory, 0)
        self.assertTrue(neuron.fire())           # fires again next turn

    def test_inhibit_and_dampen(self):
        neuron = Neuron("revisor")
        neuron.activation = 1.0
        neuron.dampen()
        self.assertAlmostEqual(neuron.activation, 0.5)
        neuron.inhibit()
        self.assertEqual(neuron.activation, 1.0)

    def test_invalid_neuron_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "espacios"):
            Neuron("dos palabras")
        with self.assertRaisesRegex(ValueError, "Rol"):
            Neuron("x", "inventado")
        with self.assertRaisesRegex(ValueError, "activación"):
            Neuron("x", activation=2.0)


class BoardTests(unittest.TestCase):
    def test_board_builds_reserved_neurons_and_workers(self):
        board = Board("publicar la web", ("revisor", "pruebas", "docs"))
        self.assertEqual(set(board.neurons), {"coordinador", "verificador", "monitor",
                                              "revisor", "pruebas", "docs"})
        self.assertEqual(board.neurons["verificador"].role, "verifier")
        self.assertEqual(board.neurons["verificador"].weight, ROLE_WEIGHTS["verifier"])
        self.assertTrue(all(n.activation == 0.0 for n in board.neurons.values()))

    def test_duplicate_worker_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "distintos"):
            Board("objetivo", ("revisor", "revisor"))

    def test_reserved_worker_name_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "reservados"):
            Board("objetivo", ("coordinador",))

    def test_post_raises_activation_and_digest_changes(self):
        board = Board("objetivo", ("revisor",))
        before = board.digest()
        board.post("coordinador", "revisor", "brief", {"task": "revisar"})
        self.assertGreater(board.neurons["revisor"].activation, 0.0)
        self.assertNotEqual(before, board.digest())

    def test_posting_the_same_brief_twice_is_idempotent(self):
        left = Board("objetivo", ("revisor",))
        right = Board("objetivo", ("revisor",))
        for _ in range(2):
            left.post("coordinador", "revisor", "brief", {"task": "revisar"})
        right.post("coordinador", "revisor", "brief", {"task": "revisar"})
        right.post("coordinador", "revisor", "brief", {"task": "revisar"})
        self.assertEqual(left.digest(), right.digest())

    def test_unknown_neuron_is_rejected(self):
        board = Board("objetivo", ("revisor",))
        with self.assertRaisesRegex(ValueError, "no existe"):
            board.post("coordinador", "fantasma", "brief", {})

    def test_decide_dispatches_at_most_three_in_alphabetical_order(self):
        workers = ("zeta", "alfa", "beta", "gamma", "delta")
        board = Board("objetivo", workers)
        for name in workers:
            board.neurons[name].activation = 1.0
        result = board.decide()
        self.assertEqual(result["decision"], "dispatch")
        self.assertLessEqual(len(result["dispatched"]), 3)
        self.assertEqual(result["dispatched"], ["alfa", "beta", "delta"])

    def test_stop_when_no_worker_reaches_threshold(self):
        board = Board("objetivo", ("revisor",))
        result = board.decide()
        self.assertEqual(result["decision"], "stop")
        self.assertEqual(board.stop_reason, "no_new_signals")

    def test_digest_is_stable_and_roundtrips(self):
        board = Board("objetivo", ("revisor", "docs"))
        board.post("coordinador", "revisor", "brief", {"task": "a"})
        digest = board.digest()
        restored = Board.from_dict(board.as_dict())
        self.assertEqual(digest, restored.digest())
        self.assertEqual(board_id("objetivo", ("revisor", "docs")),
                         board_id("objetivo", ("revisor", "docs")))

    def test_board_id_is_deterministic(self):
        self.assertEqual(board_id("g", ("a", "b")), board_id("g", ("a", "b")))
        self.assertNotEqual(board_id("g", ("a", "b")), board_id("g", ("b", "a")))

    def test_sigmoid_and_clip(self):
        self.assertEqual(clip(-1.0), 0.0)
        self.assertEqual(clip(2.0), 1.0)
        self.assertAlmostEqual(sigmoid(0.0), 0.5)
        self.assertGreater(sigmoid(10.0), sigmoid(0.0))
        self.assertLess(sigmoid(-10.0), sigmoid(0.0))


class SwarmLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name))
        self.board = Board("publicar la web", ("revisor", "docs"))
        self.board.post("coordinador", "revisor", "brief", {"task": "revisar"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_load_board_roundtrip(self):
        self.ledger.save_swarm_board("p", "b1", self.board.goal, self.board.as_dict())
        state = self.ledger.load_swarm_board("b1")
        self.assertIsNotNone(state)
        self.assertEqual(state["goal"], self.board.goal)
        self.assertEqual(state["neurons"]["revisor"]["activation"],
                         self.board.neurons["revisor"].activation)

    def test_load_unknown_board_returns_none(self):
        self.assertIsNone(self.ledger.load_swarm_board("no-existe"))

    def test_corrupted_state_is_detected(self):
        self.ledger.save_swarm_board("p", "b2", self.board.goal, self.board.as_dict())
        with self.ledger.connect() as db:
            db.execute("UPDATE swarm_boards SET state='{}' WHERE id='b2'")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.ledger.load_swarm_board("b2")

    def test_steps_are_recorded_and_listed(self):
        self.ledger.record_swarm_step("b3", 1, "dispatch", 0.75, "open", 0, {"dispatched": ["revisor"]})
        steps = self.ledger.swarm_steps("b3")
        self.assertEqual(len(steps), 1)
        self.assertEqual((steps[0]["decision"], steps[0]["turn"]), ("dispatch", 1))


if __name__ == "__main__":
    unittest.main()
