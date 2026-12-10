import heapq
import itertools
import math
import unittest
from dataclasses import replace
from fractions import Fraction

import pytest

import lotbound
from lotbound import core
from lotbound.core import AuditResult, Stratum, Witness, audit, verify, worst_case


def test_assess_returns_an_exact_witness_and_supports_equality():
    design = [Stratum("Front", 5, 4), Stratum("Back", 5, 1)]
    result = lotbound.assess(iter(design), 4, "0.04")

    assert isinstance(result, lotbound.AssessmentResult)
    assert result.strata == tuple(design)
    assert result.tolerance_count == 4
    assert result.alpha == Fraction(1, 25)
    assert result.first_unacceptable == Witness((1, 4), Fraction(1, 25))
    assert result.zero_findings_support_tolerance is True


def test_assess_detects_untested_coverage_and_handles_full_lot_tolerance():
    design = [Stratum("Front", 5, 4), Stratum("Back", 5, 0)]
    result = lotbound.assess(design, 4)
    assert result.first_unacceptable == Witness((0, 5), Fraction(1))
    assert result.zero_findings_support_tolerance is False

    full_lot = lotbound.assess(design, 10)
    assert full_lot.first_unacceptable is None
    assert full_lot.zero_findings_support_tolerance is True


@pytest.mark.parametrize("tolerance", [-1, 6, True])
def test_assess_rejects_tolerances_outside_the_design(tolerance):
    with pytest.raises(ValueError, match="between zero and the lot size"):
        lotbound.assess([Stratum("Lot", 5, 1)], tolerance)


def test_full_lot_tolerance_still_checks_alpha():
    with pytest.raises(ValueError, match="strictly between zero and one"):
        lotbound.assess([Stratum("Lot", 5, 1)], 5, "0")


def test_rank_counts_share_work_for_identical_strata_without_changing_ties(monkeypatch):
    design = tuple(Stratum(f"Zone {index}", 5, 1) for index in range(16))
    calls = []
    count_at_most = core._count_at_most

    def record_count(*args):
        calls.append(args)
        return count_at_most(*args)

    monkeypatch.setattr(core, "_count_at_most", record_count)
    result = worst_case(design, 2)

    assert result == Witness((1, 1) + (0,) * 14, Fraction(16, 25))
    # One rank count per probe, one per zone for the final allocation, and two ties.
    assert len(calls) <= len(design) + 10


def brute_probability(strata, allocation):
    probability = Fraction(1)
    for stratum, defects in zip(strata, allocation):
        # Enumerate the possible samples from a fixed set of defect locations.
        avoided = sum(
            all(item >= defects for item in sample)
            for sample in itertools.combinations(range(stratum.population), stratum.sample)
        )
        probability *= Fraction(avoided, math.comb(stratum.population, stratum.sample))
    return probability


def brute_maximum_by_total(strata):
    best = [Fraction(0)] * (1 + sum(s.population for s in strata))
    for allocation in itertools.product(*(range(s.population + 1) for s in strata)):
        total = sum(allocation)
        best[total] = max(best[total], brute_probability(strata, allocation))
    return best


def tiny_designs():
    sizes = [(population, n) for population in range(1, 5) for n in range(population + 1)]
    designs = itertools.chain(itertools.product(sizes, repeat=2), [((3, 2), (4, 1), (2, 0))])
    for design in designs:
        yield tuple(Stratum(str(i), population, n) for i, (population, n) in enumerate(design))


def exact_marginal_steps(strata):
    """Stream selected strata and factors by merging sorted rational-cost lists."""
    choices = [
        (Fraction(stratum.sample, stratum.population), index, stratum.population)
        for index, stratum in enumerate(strata)
        if stratum.sample < stratum.population
    ]
    heapq.heapify(choices)
    while choices:
        loss, index, available = heapq.heappop(choices)
        yield index, 1 - loss
        available -= 1
        sample = strata[index].sample
        if available > sample:
            heapq.heappush(choices, (Fraction(sample, available), index, available))


def brute_two_strata_maximum(strata, defects):
    first, second = strata
    denominator = math.comb(first.population, first.sample) * math.comb(second.population, second.sample)
    numerator = max(
        math.comb(first.population - left, first.sample)
        * math.comb(second.population - (defects - left), second.sample)
        for left in range(defects + 1)
    )
    return Fraction(numerator, denominator)


class WorstCaseTests(unittest.TestCase):
    def test_worst_case_matches_exhaustive_allocations(self):
        for strata in tiny_designs():
            for defects, maximum in enumerate(brute_maximum_by_total(strata)):
                with self.subTest(strata=strata, defects=defects):
                    actual = worst_case(iter(strata), defects)
                    self.assertEqual(actual.total, defects)
                    self.assertEqual(actual.probability, maximum)
                    self.assertEqual(brute_probability(strata, actual.defects), maximum)

    def test_equal_increments_use_input_order(self):
        strata = (Stratum("first", 5, 1), Stratum("second", 10, 2))
        self.assertEqual(worst_case(strata, 1), Witness((1, 0), Fraction(4, 5)))
        self.assertEqual(worst_case(strata, 2), Witness((1, 1), Fraction(16, 25)))

    def test_invalid_defect_counts_are_rejected(self):
        strata = (Stratum("lot", 10, 4),)
        for count in (-1, 11, 0.0, True):
            with self.subTest(count=count), self.assertRaises((ValueError, TypeError)):
                worst_case(strata, count)


class AuditTests(unittest.TestCase):
    def test_maximum_design_matches_exact_marginal_cutoffs_and_ties(self):
        stratum_count = 128
        base, extra = divmod(1_000_000, stratum_count)
        strata = []
        for index in range(stratum_count):
            population = base + (index < extra)
            sample = {0: 0, 1: 2, 2: 2, 3: population}.get(
                index, population * (1 + index % 19) // 20
            )
            strata.append(Stratum(f"Area {index}", population, sample))

        alpha = Fraction(1, 10**12)
        allocation = [0] * stratum_count
        probability = Fraction(1)
        tie_total = strata[0].population + 1
        upper = excluded = None
        for total, (index, factor) in enumerate(exact_marginal_steps(strata), 1):
            allocation[index] += 1
            next_probability = probability * factor
            if total == tie_total:
                self.assertEqual(allocation[:3], [strata[0].population, 1, 0])
                self.assertEqual(worst_case(strata, total), Witness(tuple(allocation), next_probability))
            if next_probability <= alpha:
                excluded = Witness(tuple(allocation), next_probability)
                allocation[index] -= 1
                upper = Witness(tuple(allocation), probability)
                break
            probability = next_probability

        self.assertIsNotNone(upper)
        self.assertIsNotNone(excluded)
        result = audit(strata, alpha)
        self.assertEqual(result.upper, upper)
        self.assertEqual(result.first_excluded, excluded)
        self.assertEqual(worst_case(strata, excluded.total), excluded)
        self.assertTrue(verify(result))

        first_impossible = 1 + sum(stratum.population - stratum.sample for stratum in strata)
        impossible = worst_case(strata, first_impossible)
        self.assertEqual(impossible.total, first_impossible)
        self.assertEqual(impossible.probability, Fraction(0))

    def test_tiny_designs_match_both_exact_cutoff_witnesses(self):
        for strata in tiny_designs():
            probabilities = brute_maximum_by_total(strata)
            nominal_risks = {Fraction(1, 20), Fraction(1, 3), Fraction(1, 2)}
            tie_risks = {probability for probability in probabilities if 0 < probability < 1}
            for alpha in sorted(nominal_risks | tie_risks):
                with self.subTest(strata=strata, alpha=alpha):
                    upper = max(total for total, p in enumerate(probabilities) if p > alpha)
                    result = audit(strata, alpha)
                    self.assertEqual(result.upper.total, upper)
                    self.assertEqual(result.upper.probability, probabilities[upper])
                    if upper + 1 == len(probabilities):
                        self.assertIsNone(result.first_excluded)
                    else:
                        self.assertIsNotNone(result.first_excluded)
                        self.assertEqual(result.first_excluded.total, upper + 1)
                        self.assertEqual(result.first_excluded.probability, probabilities[upper + 1])

    def test_published_hypergeometric_examples(self):
        # Gross and Frankel (1988), section III, p. 725.
        # https://www.asasrms.org/Proceedings/papers/1988_134.pdf
        # At D=28 for (100, 500), the exact maximum is 0.0501405436584... .
        # The printed limit of 28 is the last retained count for this design.
        for samples, excluded in (((200, 400), 14), ((100, 500), 29)):
            strata = (Stratum("A", 1000, samples[0]), Stratum("B", 2000, samples[1]))
            with self.subTest(samples=samples):
                result = audit(strata)
                self.assertEqual(result.upper.total, excluded - 1)
                self.assertEqual(result.first_excluded.total, excluded)
                self.assertEqual(result.upper.probability, brute_two_strata_maximum(strata, excluded - 1))
                self.assertEqual(result.first_excluded.probability, brute_two_strata_maximum(strata, excluded))
                self.assertTrue(verify(result))

    def test_coverage_for_all_tiny_population_defect_allocations(self):
        for design in (((1, 0), (3, 2)), ((3, 1), (4, 2)), ((3, 3), (2, 0))):
            strata = tuple(Stratum(str(i), population, n) for i, (population, n) in enumerate(design))
            for alpha in (Fraction(1, 20), Fraction(1, 3), Fraction(1, 2)):
                result = audit(strata, alpha)
                # Reporting the population total for any nonzero finding makes undercoverage
                # possible only for the all-zero sample. Its probability is counted directly.
                for allocation in itertools.product(*(range(s.population + 1) for s in strata)):
                    with self.subTest(design=design, alpha=alpha, allocation=allocation):
                        if sum(allocation) > result.upper.total:
                            self.assertLessEqual(brute_probability(strata, allocation), alpha)

    def test_exact_alpha_equality_excludes_count(self):
        result = audit([Stratum("lot", 4, 1)], "0.5")
        self.assertEqual(result.upper, Witness((1,), Fraction(3, 4)))
        self.assertEqual(result.first_excluded, Witness((2,), Fraction(1, 2)))
        self.assertTrue(verify(result))

    def test_unsampled_strata_receive_defects_until_capacity(self):
        strata = (Stratum("sampled", 4, 1), Stratum("unreviewed", 3, 0))
        result = audit(strata, Fraction(1, 2))
        self.assertEqual(result.upper, Witness((1, 3), Fraction(3, 4)))
        self.assertEqual(result.first_excluded, Witness((2, 3), Fraction(1, 2)))
        self.assertTrue(verify(result))

    def test_no_sample_yields_population_as_upper_bound(self):
        strata = (Stratum("first", 100, 0), Stratum("second", 900, 0))
        result = audit(strata)
        self.assertEqual(result.upper, Witness((100, 900), Fraction(1)))
        self.assertIsNone(result.first_excluded)
        self.assertTrue(verify(result))

    def test_census_has_zero_upper_bound(self):
        strata = (Stratum("first", 2, 2), Stratum("second", 1, 1))
        result = audit(strata)
        self.assertEqual(result.upper, Witness((0, 0), Fraction(1)))
        self.assertEqual(result.first_excluded.probability, 0)
        self.assertEqual(result.first_excluded.total, 1)
        self.assertTrue(verify(result))

    def test_sparse_million_unit_lot_at_minimum_documented_alpha(self):
        result = audit((Stratum("lot", 1_000_000, 1),), "1e-12")
        self.assertEqual(result.upper, Witness((999_999,), Fraction(1, 1_000_000)))
        self.assertEqual(result.first_excluded, Witness((1_000_000,), Fraction(0)))
        self.assertTrue(verify(result))

    def test_rejects_invalid_alpha(self):
        strata = (Stratum("lot", 4, 1),)
        for alpha in (0.05, Fraction(0), Fraction(1), Fraction(-1, 2), "invalid", "1/0"):
            with self.subTest(alpha=alpha), self.assertRaises((ValueError, TypeError)):
                audit(strata, alpha)

    def test_rejects_invalid_strata(self):
        cases = [
            (),
            (Stratum("lot", 0, 0),),
            (Stratum("lot", 4, 5),),
            (Stratum("lot", 4, -1),),
            (Stratum("lot", 4, False),),
            (Stratum("lot", 4.0, 0),),
            (Stratum("lot", 1_000_000, 1), Stratum("second", 1, 0)),
            (Stratum("lot", 4, 1), Stratum("lot", 3, 1)),
            (Stratum("", 4, 1),),
            (Stratum(" lot", 4, 1),),
            (Stratum("line\nbreak", 4, 1),),
            (Stratum("a" * 65, 4, 1),),
            tuple(Stratum(str(i), 1, 0) for i in range(129)),
        ]
        for strata in cases:
            with self.subTest(strata=strata), self.assertRaises((ValueError, TypeError)):
                audit(strata)


class VerificationTests(unittest.TestCase):
    def test_rejects_suboptimal_witness_even_with_right_probability(self):
        strata = (Stratum("heavily sampled", 4, 3), Stratum("lightly sampled", 4, 1))
        result = audit(strata, Fraction(1, 2))
        self.assertEqual(result, AuditResult(strata, Fraction(1, 2), Witness((0, 1), Fraction(3, 4)), Witness((0, 2), Fraction(1, 2))))
        # The substituted allocation has the correct joint probability and lies below alpha,
        # but fails to maximize the joint probability at the excluded total.
        forged = replace(result, first_excluded=Witness((1, 1), Fraction(3, 16)))
        self.assertFalse(verify(forged))

    def test_rejects_inconsistent_and_nonadjacent_witnesses(self):
        strata = (Stratum("lot", 4, 1),)
        result = audit(strata, Fraction(1, 2))
        for forged in (
            replace(result, upper=Witness((1,), Fraction(7, 8))),
            replace(result, upper=Witness((1,), 0.75)),
            replace(result, upper=Witness((1, 0), Fraction(3, 4))),
            replace(result, upper=Witness((True,), Fraction(3, 4))),
            replace(result, first_excluded=Witness((3,), Fraction(1, 4))),
            replace(result, first_excluded=None),
            replace(result, alpha=Fraction(3, 4)),
            replace(result, alpha=0.5),
            replace(result, strata=(Stratum("lot", -1, 0),)),
        ):
            with self.subTest(forged=forged):
                self.assertFalse(verify(forged))

    def test_accepts_tied_extremal_allocation(self):
        strata = (Stratum("first", 4, 1), Stratum("second", 4, 1))
        result = audit(strata, Fraction(2, 3))
        alternative = replace(result, upper=Witness((0, 1), Fraction(3, 4)))
        self.assertTrue(verify(alternative))
