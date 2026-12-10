"""Find a smallest zero-finding inspection design for a preset tolerance."""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from heapq import heapify, heappop, heappush
from math import ceil, floor
from typing import Callable, Iterable, Optional

from .core import (
    AssessmentResult,
    Stratum,
    _allocation,
    _excludes,
    _probability,
    _validated_alpha,
    _validated_strata,
    assess,
    validate_tolerance,
)


_POWER_SCALE = 1 << 64


def _scaled_power(base: Fraction, exponent: int, *, round_up: bool = False) -> int:
    """Bound a power by rounding every multiplication in the same direction."""
    rounding = _POWER_SCALE - 1 if round_up else 0
    direction = base.denominator - 1 if round_up else 0
    factor = (_POWER_SCALE * base.numerator + direction) // base.denominator
    result = _POWER_SCALE
    while exponent:
        if exponent & 1:
            result = (result * factor + rounding) // _POWER_SCALE
        exponent >>= 1
        factor = (factor * factor + rounding) // _POWER_SCALE
    return result


def _first_passing(low: int, high: int, passes: Callable[[int], bool]) -> int:
    """Find the first passing integer in a monotone interval with a passing end."""
    while low < high:
        middle = (low + high) // 2
        if passes(middle):
            high = middle
        else:
            low = middle + 1
    return low


def _passes(strata: tuple[Stratum, ...], defects: int, alpha: Fraction) -> bool:
    return _excludes(strata, _allocation(strata, defects), alpha)


def _minimum_pool_sample(population: int, defects: int, alpha: Fraction) -> int:
    if defects > population:
        return 0
    return _first_passing(
        0, population - defects + 1,
        lambda n: _excludes((Stratum("", population, n),), (defects,), alpha),
    )


def _active_factors(size: int, sample: int, threshold: Fraction) -> int:
    """Count survival factors strictly above the threshold."""
    return max(0, size - floor(sample / (1 - threshold)))


def _gain_parts(size: int, sample: int, threshold: Fraction) -> tuple[Fraction, int]:
    before = _active_factors(size, sample, threshold)
    after = _active_factors(size, sample + 1, threshold)
    # The factors shared by both products telescope. The remaining factors
    # are themselves a miss probability on the population left after 'after'.
    tail = _probability((Stratum("", size - after, sample),), (before - after,))
    return Fraction(size - sample, size - sample - after) * tail, before - after


@dataclass(frozen=True)
class _DrawGain:
    multiplier: Fraction
    exponent: int
    threshold: Fraction
    lower: Fraction
    upper: Optional[Fraction]
    index: int

    def __lt__(self, other: "_DrawGain") -> bool:
        # Equal-sized strata can share the cached gain calculation.
        if self.multiplier is other.multiplier and self.exponent == other.exponent:
            return self.index < other.index
        # Highest gain first. Compare certified intervals before building
        # large exact powers. All entries in the heap use the same threshold.
        if other.upper is not None and self.lower > other.upper:
            return True
        if self.upper is not None and self.upper < other.lower:
            return False
        left = self.multiplier
        right = other.multiplier
        difference = self.exponent - other.exponent
        if difference > 0:
            right *= self.threshold ** difference
        elif difference < 0:
            left *= self.threshold ** -difference
        return left > right or (left == right and self.index < other.index)


def _minimum_at_threshold(
    strata: tuple[Stratum, ...], lower: tuple[int, ...], upper: tuple[int, ...],
    budget: int, threshold: Fraction,
) -> tuple[Stratum, ...]:
    # Marginal gains decrease with sample size. Compare the truncated log
    # terms in the gain at n+1 and denominator d+1 with those at n and d:
    # dividing both arguments by (d+1)/d can only shrink their gap above 0.
    samples = list(lower)

    @lru_cache(maxsize=None)
    def power_bounds(exponent: int) -> tuple[int, int]:
        return _scaled_power(threshold, exponent), _scaled_power(threshold, exponent, round_up=True)

    @lru_cache(maxsize=None)
    def gain_values(population: int, sample: int) -> tuple[Fraction, int, Fraction, Optional[Fraction]]:
        multiplier, exponent = _gain_parts(population, sample, threshold)
        low, high = power_bounds(exponent)
        scaled = multiplier * _POWER_SCALE
        return multiplier, exponent, scaled / high, scaled / low if low else None

    def gain(index: int) -> _DrawGain:
        multiplier, exponent, low, high = gain_values(strata[index].population, samples[index])
        return _DrawGain(multiplier, exponent, threshold, low, high, index)

    available = [
        gain(index) for index, (sample, limit) in enumerate(zip(samples, upper)) if sample < limit
    ]
    heapify(available)
    for _ in range(budget - sum(samples)):
        index = heappop(available).index
        samples[index] += 1
        if samples[index] < upper[index]:
            heappush(available, gain(index))
    return tuple(Stratum(s.name, s.population, n) for s, n in zip(strata, samples))


def _find_design(
    strata: tuple[Stratum, ...], minimums: tuple[int, ...], budget: int,
    defects: int, alpha: Fraction, threshold_high: Fraction,
) -> Optional[tuple[Stratum, ...]]:
    # At a fixed budget the worst-case risk is the product of the largest K
    # survival factors r_ij = 1 - n_i/(N_i-j). For a positive risk this equals
    # min_t t**K * product(max(1, r_ij/t)), attained at the Kth factor.
    #
    # Some minimax design rounds every p*N_i up or down for a shared p.
    # For fixed t, put c = (1-t)/t. The gain from an extra draw lies between
    # max(1,c*(N-n)/(n+1)) and max(1,c*(N-n)/n), the latter infinite for n=0.
    # These products telescope after bounding max(m-1,t*(m+n)) by
    # max(m-1,n/c) from below for m>n/c, and by max(m-1,(n+1)/c) from
    # above for m>(n+1)/c, where m=N-j-n. If (ni+1)/Ni <= (nj-1)/Nj,
    # moving a draw from j to i cannot increase the objective at fixed t.
    # Among optimal designs pick one minimizing sum(ni**2/Ni). The exchange
    # would reduce that sum, so the open rate intervals for all strata overlap.
    total = sum(s.population for s in strata)
    count = len(strata)
    lower = tuple(max(m, (budget - count) * s.population // total) for s, m in zip(strata, minimums))
    upper = tuple(min(s.population, ceil(Fraction((budget + count) * s.population, total))) for s in strata)
    if any(lo > hi for lo, hi in zip(lower, upper)) or not sum(lower) <= budget <= sum(upper):
        return None

    if all(s.population == strata[0].population for s in strata):
        base, extra = divmod(budget, count)
        design = tuple(Stratum(s.name, s.population, base + (i < extra)) for i, s in enumerate(strata))
        return design if _passes(design, defects, alpha) else None

    # At most K-1 factors exceed a minimizing threshold t. At least
    # total - budget/(1-t) exceed it, giving the following lower bound.
    threshold_low = 1 - Fraction(budget, total - defects + 1)
    candidates = set()
    for s, lo, hi in zip(strata, lower, upper):
        for sample in range(max(1, lo), hi + 1):
            first = max(sample + 1, s.population - defects + 1, ceil(sample / (1 - threshold_low)))
            last = s.population if threshold_high == 1 else min(
                s.population, floor(sample / (1 - threshold_high))
            )
            if first <= last:
                candidates.add((sample, first, last))

    def search(
        ranges: list[tuple[int, int, int]], known: Optional[tuple[Fraction, Fraction]] = None,
    ) -> Optional[tuple[Stratum, ...]]:
        if not ranges:
            return None
        left = min(1 - Fraction(n, first) for n, first, _ in ranges)
        right = max(1 - Fraction(n, last) for n, _, last in ranges)
        if known is None or right != known[0]:
            design = _minimum_at_threshold(strata, lower, upper, budget, right)
            if _passes(design, defects, alpha):
                return design
            if left == right:
                return None
            active = tuple(_active_factors(s.population, s.sample, right) for s in design)
            denominator = _scaled_power(right, sum(active), round_up=True)
            product_bound = _probability(design, active) / denominator
            known = (right, product_bound)
        else:
            product_bound = known[1]

        # Each truncated factor decreases with t. At every t in this
        # interval the score of any design is at least left**K times the
        # optimized truncated product at the right endpoint.
        if left == right or _scaled_power(left, defects) * product_bound > alpha:
            return None
        middle = (left + right) / 2
        below, above = [], []
        for n, first, last in ranges:
            split = floor(n / (1 - middle))
            if first <= split:
                below.append((n, first, min(last, split)))
            if split < last:
                above.append((n, max(first, split + 1), last))
        return search(below) or search(above, known)

    return search(list(candidates))


def plan_sample(strata: Iterable[Stratum], tolerance: int, alpha: Fraction) -> AssessmentResult:
    """Minimize total draws, using the stratum names and populations as input."""
    strata = _validated_strata(strata)
    alpha = _validated_alpha(alpha)
    total = sum(s.population for s in strata)
    validate_tolerance(tolerance, total)
    if tolerance == total:
        return assess((Stratum(s.name, s.population, 0) for s in strata), tolerance, alpha)

    defects = tolerance + 1
    minimums = tuple(_minimum_pool_sample(s.population, defects, alpha) for s in strata)
    low = max(sum(minimums), _minimum_pool_sample(total, defects, alpha))

    def proportional(budget: int) -> tuple[Stratum, ...]:
        return tuple(Stratum(s.name, s.population, (s.population * budget + total - 1) // total) for s in strata)

    # The proportional search gives a feasible ceiling. The second search
    # checks all allocations that could improve it, with exact pruning.
    census_cutoff = total - tolerance
    seed = _first_passing(low, census_cutoff, lambda n: _passes(proportional(n), defects, alpha))
    best = proportional(seed)
    if sum(s.sample for s in best) > census_cutoff:
        # Any design with fewer uninspected units than the defect count passes.
        remaining = census_cutoff
        design = []
        for s in best:
            sample = min(s.sample, remaining)
            design.append(Stratum(s.name, s.population, sample))
            remaining -= sample
        best = tuple(design)
    high = sum(s.sample for s in best)
    # A feasible Kth factor satisfies t**K <= alpha. Round the power down
    # to find an upper bound for t. The candidate thresholds stay exact.
    def at_or_above_alpha(point: int) -> bool:
        risk = _scaled_power(Fraction(point, _POWER_SCALE), defects)
        return risk * alpha.denominator >= _POWER_SCALE * alpha.numerator

    upper = _first_passing(0, _POWER_SCALE, at_or_above_alpha)
    threshold_high = Fraction(upper, _POWER_SCALE)
    while low < high:
        budget = (low + high) // 2
        design = _find_design(strata, minimums, budget, defects, alpha, threshold_high)
        if design is None:
            low = budget + 1
        else:
            high = budget
            best = design

    return assess(best, tolerance, alpha)
