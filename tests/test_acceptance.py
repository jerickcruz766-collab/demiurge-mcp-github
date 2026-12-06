"""Tests for the deterministic acceptance gate (TAME + paired permutation)."""

import unittest

from demiurge.acceptance import GATE_VERSION, accept, digest


class AcceptanceGateTests(unittest.TestCase):
    def test_real_improvement_is_accepted(self):
        baseline = {"checks": [0.4, 0.5, 0.3, 0.6, 0.4, 0.5]}
        candidate = {"checks": [0.8, 0.9, 0.7, 0.9, 0.8, 0.9]}
        verdict = accept(candidate, baseline, anchor={"checks": 0.4})
        self.assertTrue(verdict.accepted, verdict.as_dict())
        self.assertEqual(verdict.reason, "accepted")
        self.assertLessEqual(verdict.p_value, 0.05)

    def test_decoy_is_rejected(self):
        # A candidate that looks plausible but is not better than the baseline.
        baseline = {"checks": [0.5, 0.5, 0.5, 0.5, 0.5, 0.5]}
        decoy = {"checks": [0.5, 0.5, 0.5, 0.5, 0.5, 0.5]}
        verdict = accept(decoy, baseline, anchor={"checks": 0.5})
        self.assertFalse(verdict.accepted)
        self.assertIn(verdict.reason,
                      {"not_significant", "average_below_margin", "category_below_tolerance"})

    def test_average_up_but_category_below_tolerance_is_rejected(self):
        baseline = {"easy": [0.9, 0.9, 0.9, 0.9, 0.9, 0.9],
                    "hard": [0.5, 0.5, 0.5, 0.5, 0.5, 0.5]}
        candidate = {"easy": [0.95, 0.95, 0.95, 0.95, 0.95, 0.95],
                     "hard": [0.1, 0.1, 0.1, 0.1, 0.1, 0.1]}
        verdict = accept(candidate, baseline, anchor={"easy": 0.9, "hard": 0.5})
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.reason, "category_below_tolerance")

    def test_four_cases_cannot_reach_significance(self):
        # A one-sided sign-flip test needs at least five positive pairs for p <= 0.05.
        baseline = {"checks": [0.5, 0.5, 0.5, 0.5]}
        candidate = {"checks": [0.9, 0.9, 0.9, 0.9]}
        verdict = accept(candidate, baseline, anchor={"checks": 0.5})
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.reason, "insufficient_evidence")

    def test_insufficient_cases_is_rejected(self):
        baseline = {"checks": [0.5, 0.5]}
        candidate = {"checks": [0.9, 0.9]}
        verdict = accept(candidate, baseline, anchor={"checks": 0.5})
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.reason, "insufficient_evidence")

    def test_category_tolerance_is_configurable(self):
        baseline = {"checks": [0.5] * 6}
        candidate = {"checks": [0.5] * 6}
        # A large tolerance and zero-margin noise still cannot manufacture a positive average.
        verdict = accept(candidate, baseline, anchor={"checks": 0.5},
                         tolerances={"checks": 1.0})
        self.assertFalse(verdict.accepted)

    def test_same_input_same_verdict(self):
        baseline = {"checks": [0.3, 0.4, 0.5, 0.4, 0.3, 0.4]}
        candidate = {"checks": [0.7, 0.8, 0.9, 0.8, 0.7, 0.8]}
        first = accept(candidate, baseline, anchor={"checks": 0.3}).as_dict()
        second = accept(candidate, baseline, anchor={"checks": 0.3}).as_dict()
        self.assertEqual(first, second)
        self.assertEqual(first["gate_version"], GATE_VERSION)

    def test_missing_anchor_fails_loudly(self):
        with self.assertRaises(ValueError):
            accept({"a": [0.5, 0.6, 0.7]}, {"a": [0.4, 0.5, 0.6]}, anchor={"b": 0.5})

    def test_mismatched_lengths_fail_loudly(self):
        with self.assertRaises(ValueError):
            accept({"a": [0.5, 0.6]}, {"a": [0.4, 0.5, 0.6]})

    def test_out_of_range_fails_loudly(self):
        with self.assertRaises(ValueError):
            accept({"a": [1.5, 0.6, 0.7]}, {"a": [0.4, 0.5, 0.6]})

    def test_digest_is_stable_and_order_independent(self):
        left = {"b": [0.2, 0.3], "a": [0.1]}
        right = {"a": [0.1], "b": [0.2, 0.3]}
        self.assertEqual(digest(left), digest(right))
        self.assertNotEqual(digest(left), digest({"a": [0.1], "b": [0.9, 0.3]}))


if __name__ == "__main__":
    unittest.main()
