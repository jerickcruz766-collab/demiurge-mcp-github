"""Deterministic acceptance gate for self-improvement candidates (TAME + paired permutation).

The gate is a frozen, pure function of paired scores against fixtures. It never asks an LLM to
judge a candidate: a local LLM accepted 8/11 decoys in the LDV-RSI evaluation while the
deterministic gate accepted 0/11. The same inputs always produce the same verdict.

Design sources (verified on arXiv, December 2026):
- LDV-RSI (2611.40944): paired sign-flip permutation gate. Pooled two-sample gates are
  conservative on heterogeneous task sets and stall the loop, so this module always uses the
  paired test.
- TAME (2611.40416): an acceptance rule is a tolerance per category, an anchor, a margin over
  estimation noise, and the evaluation data. The start/record anchors keep every category within
  tolerance of its starting or best level; the incumbent anchor does not (losses accumulate).
"""

from __future__ import annotations

import hashlib
import json
import itertools
import random
from dataclasses import dataclass
from statistics import fmean, stdev
from typing import Mapping, Sequence

GATE_VERSION = 2
DEFAULT_PERMUTATIONS = 512
# A one-sided paired sign-flip test cannot reach p <= 0.05 with fewer than five positive pairs:
# 4/4 gives 1/16 = 0.0625 and 3/3 gives 1/8 = 0.125. Five is the first count that can pass.
DEFAULT_MIN_CASES = 5
DEFAULT_Z = 1.65
DEFAULT_ALPHA = 0.05
DEFAULT_TOLERANCE = 0.05
DEFAULT_SEED = 0


@dataclass(frozen=True)
class CategoryResult:
    """Per-category verdict details for auditability."""

    cases: int
    level: float
    mean_difference: float
    sigma: float
    margin: float
    p_value: float
    anchor: float
    tolerance: float
    passed: bool


@dataclass(frozen=True)
class Verdict:
    """Frozen gate verdict. `accepted` is the only deploy signal."""

    accepted: bool
    reason: str
    p_value: float
    mean_difference: float
    margin: float
    categories: dict[str, CategoryResult]
    gate_version: int = GATE_VERSION

    def as_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "p_value": round(self.p_value, 6),
            "mean_difference": round(self.mean_difference, 6),
            "margin": round(self.margin, 6),
            "gate_version": self.gate_version,
            "categories": {
                name: {
                    "cases": result.cases,
                    "level": round(result.level, 6),
                    "mean_difference": round(result.mean_difference, 6),
                    "sigma": round(result.sigma, 6),
                    "margin": round(result.margin, 6),
                    "p_value": round(result.p_value, 6),
                    "anchor": result.anchor,
                    "tolerance": result.tolerance,
                    "passed": result.passed,
                }
                for name, result in self.categories.items()
            },
        }


def _paired_differences(candidate: Sequence[float], baseline: Sequence[float]) -> list[float]:
    if len(candidate) != len(baseline):
        raise ValueError("Cada categoría necesita la misma cantidad de casos emparejados.")
    if not candidate:
        raise ValueError("Cada categoría necesita al menos un caso emparejado.")
    if any(type(value) not in (int, float) or not 0.0 <= value <= 1.0 for value in candidate):
        raise ValueError("Las puntuaciones del candidato deben estar entre 0 y 1.")
    if any(type(value) not in (int, float) or not 0.0 <= value <= 1.0 for value in baseline):
        raise ValueError("Las puntuaciones base deben estar entre 0 y 1.")
    return [float(c) - float(b) for c, b in zip(candidate, baseline)]


def _permutation_p(differences: Sequence[float], permutations: int, seed: int) -> float:
    """One-sided paired sign-flip permutation test (the candidate must not be worse).

    The test is deliberately one-sided: a candidate that is not better must not be deployed.
    When the full sign space fits in the budget (2^n <= permutations) every sign pattern is
    enumerated, so the p-value is exact and deterministic instead of a Monte Carlo estimate.
    """
    if not differences:
        return 1.0
    observed = fmean(differences)
    n = len(differences)
    if n <= 9 and (1 << n) <= permutations:
        total = 1 << n
        at_least = 0
        for signs in itertools.product((1, -1), repeat=n):
            if fmean(s * value for s, value in zip(signs, differences)) >= observed:
                at_least += 1
        # Exact enumeration needs no +1 correction (that is only for the Monte Carlo estimate).
        return at_least / total
    rng = random.Random(seed)
    at_least = 0
    for _ in range(permutations):
        flipped = fmean(value if rng.random() < 0.5 else -value for value in differences)
        if flipped >= observed:
            at_least += 1
    return (1 + at_least) / (permutations + 1)


def _student_t(degrees: float) -> float:
    """Student-t 0.95 quantile (df = n - 1), used instead of the normal z for small n.

    z=1.65 is anticonservative with small samples; the tabulated t quantiles below are the
    standard 95% one-sided values. Integer df are looked up; fractional df use the nearest
    integer (the floor) to stay conservative.
    """
    table = {
        1: 6.314, 2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895, 8: 1.860,
        9: 1.833, 10: 1.812, 12: 1.782, 15: 1.753, 20: 1.725, 30: 1.697,
    }
    import math
    if math.isinf(degrees):
        return 1.645
    key = max(1, int(degrees))
    if key in table:
        return table[key]
    candidates = [k for k in table if k <= key]
    if candidates:
        return table[max(candidates)]
    return table[1]


def _anchor(category: str, anchor: Mapping[str, float] | None, fallback: float) -> float:
    if anchor is None:
        return fallback
    if category not in anchor:
        raise ValueError(f"Falta el ancla (start/record) de la categoría '{category}'.")
    return float(anchor[category])


def _tolerance(category: str, tolerances: Mapping[str, float] | None) -> float:
    if tolerances is None:
        return DEFAULT_TOLERANCE
    return float(tolerances.get(category, DEFAULT_TOLERANCE))


def accept(
    candidate: Mapping[str, Sequence[float]],
    baseline: Mapping[str, Sequence[float]],
    anchor: Mapping[str, float] | None = None,
    tolerances: Mapping[str, float] | None = None,
    *,
    z: float = DEFAULT_Z,
    alpha: float = DEFAULT_ALPHA,
    min_cases: int = DEFAULT_MIN_CASES,
    permutations: int = DEFAULT_PERMUTATIONS,
    seed: int = DEFAULT_SEED,
) -> Verdict:
    """Evaluate a candidate against paired baseline scores with the TAME rule.

    `candidate` and `baseline` map a category name to a sequence of per-case scores in [0, 1].
    The same case appears at the same index in both sequences, so the test is paired.

    The candidate is accepted only when:
    1. every category has at least `min_cases` paired cases;
    2. the global paired permutation test is significant (`p <= alpha`);
    3. the global mean difference does not fall below its margin (`mean - margin >= 0`);
    4. no category drops below its anchor minus tolerance minus its own margin.
    """
    if not candidate:
        raise ValueError("La evaluación necesita al menos una categoría.")
    if set(candidate) != set(baseline):
        raise ValueError("El candidato y la base deben cubrir las mismas categorías.")
    if permutations < 1:
        raise ValueError("El número de permutaciones debe ser positivo.")
    if not 0 < alpha < 1:
        raise ValueError("alpha debe estar entre 0 y 1.")
    if z <= 0:
        raise ValueError("El margen z debe ser positivo.")
    if min_cases < 1:
        raise ValueError("min_cases debe ser al menos 1.")

    differences: list[float] = []
    categories: dict[str, CategoryResult] = {}
    # Bonferroni: each category is tested at alpha / number of categories, so the family-wise
    # error stays at alpha instead of inflating with every additional category.
    per_category_alpha = alpha / max(1, len(candidate))
    for category in sorted(candidate):
        diffs = _paired_differences(candidate[category], baseline[category])
        differences.extend(diffs)
        cases = len(diffs)
        level = fmean(candidate[category])
        mean = fmean(diffs)
        sigma = stdev(diffs) if cases > 1 else 0.0
        quantile = z if z != DEFAULT_Z else _student_t(cases - 1) if cases > 1 else _student_t(1)
        margin = quantile * sigma / (cases ** 0.5)
        p_value = _permutation_p(diffs, permutations, seed)
        category_anchor = _anchor(category, anchor, fmean(baseline[category]))
        tolerance = _tolerance(category, tolerances)
        # TAME compares the deployed LEVEL of each category against its anchor minus tolerance,
        # leaving room for estimation error. The margin is the same one used for the average.
        passed = (cases >= min_cases and level >= category_anchor - tolerance - margin
                  and p_value <= per_category_alpha)
        categories[category] = CategoryResult(
            cases=cases,
            level=level,
            mean_difference=mean,
            sigma=sigma,
            margin=margin,
            p_value=p_value,
            anchor=category_anchor,
            tolerance=tolerance,
            passed=passed,
        )

    total_cases = len(differences)
    mean_difference = fmean(differences)
    sigma = stdev(differences) if total_cases > 1 else 0.0
    quantile = z if z != DEFAULT_Z else _student_t(total_cases - 1) if total_cases > 1 else _student_t(1)
    margin = quantile * sigma / (total_cases ** 0.5)
    p_value = _permutation_p(differences, permutations, seed)

    if any(result.cases < min_cases for result in categories.values()):
        accepted, reason = False, "insufficient_evidence"
    elif any(not result.passed for result in categories.values()):
        accepted, reason = False, "category_below_tolerance"
    elif mean_difference - margin < 0:
        accepted, reason = False, "average_below_margin"
    elif p_value > alpha:
        accepted, reason = False, "not_significant"
    else:
        accepted, reason = True, "accepted"

    return Verdict(accepted, reason, p_value, mean_difference, margin, categories)


def digest(scores: Mapping[str, Sequence[float]]) -> str:
    """Stable SHA-256 of an evaluation set, used to version fixtures and candidates."""
    payload = json.dumps(
        {category: [round(float(value), 6) for value in values] for category, values in sorted(scores.items())},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
