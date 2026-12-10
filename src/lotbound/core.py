"""Exact inference after a fixed stratified sample finds zero exceptions."""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import islice
from math import comb
from typing import Iterable, Optional, Union


MAX_STRATA = 128
MAX_POPULATION = 1_000_000
DEFAULT_ALPHA = Fraction(1, 20)


@dataclass(frozen=True)
class Stratum:
    """The name, population size and fixed sample size for one stratum."""

    name: str
    population: int
    sample: int


@dataclass(frozen=True)
class Witness:
    """An allocation of exceptions, in input order, and its zero-find probability."""

    defects: tuple[int, ...]
    probability: Fraction

    @property
    def total(self) -> int:
        return sum(self.defects)


@dataclass(frozen=True)
class AuditResult:
    """The largest retained total and, when it exists, the next total."""

    strata: tuple[Stratum, ...]
    alpha: Fraction
    upper: Witness
    first_excluded: Optional[Witness]


@dataclass(frozen=True)
class AssessmentResult:
    """The exact risk at the first total above a preset tolerance, if it exists."""

    strata: tuple[Stratum, ...]
    alpha: Fraction
    tolerance_count: int
    first_unacceptable: Optional[Witness]

    @property
    def zero_findings_support_tolerance(self) -> bool:
        witness = self.first_unacceptable
        return witness is None or witness.probability <= self.alpha


_COMPARISON_ERROR = "Comparison requires the same strata, populations and confidence."


def validate_tolerance(tolerance: int, population: int) -> None:
    """Require an integer exception limit within the lot."""
    if type(tolerance) is not int or not 0 <= tolerance <= population:
        raise ValueError(
            f"Tolerance must be an integer count between zero and the lot size ({population:,}). "
            f"Received {tolerance!r}."
        )


def validate_comparison_plans(
    primary: Iterable[Stratum], comparison: Iterable[Stratum]
) -> None:
    """Require both plans to describe the same named population."""
    primary_population = {stratum.name: stratum.population for stratum in primary}
    comparison_population = {stratum.name: stratum.population for stratum in comparison}
    if primary_population != comparison_population:
        raise ValueError(_COMPARISON_ERROR)


def validate_comparison(primary: AuditResult, comparison: AuditResult) -> None:
    """Require matching populations and risk thresholds for computed results."""
    validate_comparison_plans(primary.strata, comparison.strata)
    if primary.alpha != comparison.alpha:
        raise ValueError(_COMPARISON_ERROR)


class _StrataValidationError(ValueError):
    """A validation error with indexes for sources that track input locations."""

    def __init__(
        self, message: str, index: Optional[int], previous_index: Optional[int], field: str
    ) -> None:
        super().__init__(message)
        self.index = index
        self.previous_index = previous_index
        self.field = field


def _validated_strata(
    strata: Iterable[Stratum], *, locate_errors: bool = False
) -> tuple[Stratum, ...]:
    """Validate complete designs, optionally retaining the indexes of invalid rows."""

    def invalid(
        message: str, index: Optional[int] = None, previous_index: Optional[int] = None,
        *, field: str = "stratum",
    ) -> ValueError:
        if locate_errors:
            return _StrataValidationError(message, index, previous_index, field)
        return ValueError(message)

    count_message = f"provide between 1 and {MAX_STRATA} strata"
    validated = []
    names = {}
    population = 0
    for index, stratum in enumerate(islice(strata, MAX_STRATA + 1)):
        if index == MAX_STRATA:
            raise invalid(count_message, index)
        if not isinstance(stratum, Stratum):
            raise TypeError("each stratum must be a Stratum")
        name = stratum.name
        if not (
            isinstance(name, str)
            and 1 <= len(name) <= 64
            and name.isprintable()
            and name == name.strip()
        ):
            raise invalid("stratum names must be trimmed, printable and 1–64 characters long", index)
        if name in names:
            raise invalid(f"duplicate stratum name {name!r}", index, names[name])
        names[name] = index
        if type(stratum.population) is not int or stratum.population < 1:
            raise invalid(f"population for {name!r} must be a positive integer", index, field="population")
        if type(stratum.sample) is not int or not 0 <= stratum.sample <= stratum.population:
            raise invalid(
                f"sample for {name!r} must be an integer between zero and its population", index, field="sample"
            )
        population += stratum.population
        if population > MAX_POPULATION:
            raise invalid(f"total population may not exceed {MAX_POPULATION:,}", index, field="population")
        validated.append(stratum)

    if not validated:
        raise invalid(count_message)
    return tuple(validated)


def _validated_alpha(alpha: Union[Fraction, str]) -> Fraction:
    if isinstance(alpha, str):
        try:
            alpha = Fraction(alpha)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError("alpha must be a valid rational number") from exc
    if not isinstance(alpha, Fraction):
        raise TypeError("alpha must be a Fraction or a string")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between zero and one")
    return alpha


def _count_at_most(population: int, sample: int, scale: int, bucket: int) -> int:
    # floor(scale * sample / d) <= bucket exactly when
    # d > scale * sample / (bucket + 1). Include only positive survival steps.
    if bucket < 0:
        return 0
    smallest = max(sample + 1, scale * sample // (bucket + 1) + 1)
    return max(0, population - smallest + 1)


def _allocation(strata: tuple[Stratum, ...], defects: int) -> tuple[int, ...]:
    capacities = tuple(stratum.population - stratum.sample for stratum in strata)
    remaining = defects - sum(capacities)
    if remaining >= 0:
        # Any allocation beyond the sum of the capacities has probability zero.
        allocation = list(capacities)
        for index, stratum in enumerate(strata):
            added = min(stratum.sample, remaining)
            allocation[index] += added
            remaining -= added
        return tuple(allocation)
    if defects == 0:
        return (0,) * len(strata)

    # Adding a defect when d units are still nondefective multiplies the survival
    # probability by 1 - sample/d. Each stratum's costs sample/d are increasing.
    # Two distinct ratios with denominators <= M differ by at least 1/M**2,
    # so the buckets preserve their ordering and ties exactly.
    scale = max(stratum.population for stratum in strata) ** 2 + 1
    # Identical designs have the same bucket counts. Keep the strata separate
    # when assigning the final tied counts in input order.
    counts = Counter((s.population, s.sample) for s in strata)
    lo, hi = 0, scale - 1
    while lo < hi:
        middle = (lo + hi) // 2
        count = sum(
            repeats * _count_at_most(population, sample, scale, middle)
            for (population, sample), repeats in counts.items()
        )
        if count >= defects:
            hi = middle
        else:
            lo = middle + 1

    allocation = [_count_at_most(s.population, s.sample, scale, lo - 1) for s in strata]
    remaining = defects - sum(allocation)
    for index, stratum in enumerate(strata):
        tied = _count_at_most(stratum.population, stratum.sample, scale, lo) - allocation[index]
        added = min(tied, remaining)
        allocation[index] += added
        remaining -= added
        if remaining == 0:
            break
    return tuple(allocation)


def _probability(strata: tuple[Stratum, ...], allocation: tuple[int, ...]) -> Fraction:
    if any(defects > s.population - s.sample for s, defects in zip(strata, allocation)):
        return Fraction(0)

    probability = Fraction(1)
    for stratum, defects in zip(strata, allocation):
        population, sample = stratum.population, stratum.sample
        if sample and defects:
            # The two forms are identical. Use the smaller of sample and defects
            # as the lower argument to avoid large combinations on sparse inputs.
            probability *= Fraction(
                comb(population - max(sample, defects), min(sample, defects)),
                comb(population, min(sample, defects)),
            )
    return probability


def _worst_case(strata: tuple[Stratum, ...], defects: int) -> Witness:
    allocation = _allocation(strata, defects)
    return Witness(allocation, _probability(strata, allocation))


def _excludes(strata: tuple[Stratum, ...], allocation: tuple[int, ...], alpha: Fraction) -> bool:
    # P(0) <= exp(-sum(n*k/N)) <= 2**(-sum(floor(n*k/N))). Check the
    # cheap rational upper bound before computing large exact combinations.
    exponent = sum(s.sample * k // s.population for s, k in zip(strata, allocation))
    return (alpha.numerator << exponent) >= alpha.denominator or _probability(strata, allocation) <= alpha


def worst_case(strata: Iterable[Stratum], defects: int) -> Witness:
    """Maximize the probability of zero findings at a fixed exception total."""
    strata = _validated_strata(strata)
    population = sum(stratum.population for stratum in strata)
    if type(defects) is not int or not 0 <= defects <= population:
        raise ValueError("defects must be an integer between zero and the total population")
    return _worst_case(strata, defects)


def assess(
    strata: Iterable[Stratum], tolerance_count: int, alpha: Union[Fraction, str] = DEFAULT_ALPHA
) -> AssessmentResult:
    """Assess whether this sampling design can establish a tolerance after zero findings."""
    strata = _validated_strata(strata)
    alpha = _validated_alpha(alpha)
    population = sum(stratum.population for stratum in strata)
    validate_tolerance(tolerance_count, population)
    first_unacceptable = (
        _worst_case(strata, tolerance_count + 1) if tolerance_count < population else None
    )
    return AssessmentResult(strata, alpha, tolerance_count, first_unacceptable)


def audit(strata: Iterable[Stratum], alpha: Union[Fraction, str] = DEFAULT_ALPHA) -> AuditResult:
    """Invert the exact worst-case zero-find test at one-sided level alpha."""
    strata = _validated_strata(strata)
    alpha = _validated_alpha(alpha)
    population = sum(stratum.population for stratum in strata)
    lo, hi = 0, 1 + sum(stratum.population - stratum.sample for stratum in strata)
    while lo + 1 < hi:
        middle = (lo + hi) // 2
        allocation = _allocation(strata, middle)
        if _excludes(strata, allocation, alpha):
            hi = middle
        else:
            lo = middle

    upper = _worst_case(strata, lo)
    excluded = _worst_case(strata, hi) if hi <= population else None
    return AuditResult(strata, alpha, upper, excluded)


def _verify_witness(strata: tuple[Stratum, ...], witness: Witness) -> bool:
    if not (
        isinstance(witness, Witness)
        and isinstance(witness.probability, Fraction)
        and isinstance(witness.defects, tuple)
        and len(witness.defects) == len(strata)
        and all(type(k) is int and 0 <= k <= s.population for s, k in zip(strata, witness.defects))
    ):
        return False

    pairs = tuple(zip(strata, witness.defects))
    capacity = sum(s.population - s.sample for s in strata)
    if witness.total > capacity:
        return witness.probability == 0
    if any(s.population - s.sample < k for s, k in pairs):
        return False

    # Check the largest selected cost against the smallest unselected cost.
    # Monotonicity within each stratum makes this equivalent to checking all swaps.
    last_selected = max(
        (Fraction(s.sample, s.population - k + 1) for s, k in pairs if k),
        default=Fraction(0),
    )
    next_available = min(
        (Fraction(s.sample, s.population - k) for s, k in pairs if k < s.population - s.sample),
        default=Fraction(1),
    )
    return last_selected <= next_available and witness.probability == _probability(strata, witness.defects)


def verify(result: AuditResult) -> bool:
    """Check the allocation certificates and alpha crossing without optimizing."""
    if not isinstance(result, AuditResult) or not isinstance(result.strata, tuple):
        return False
    if not isinstance(result.alpha, Fraction) or not 0 < result.alpha < 1:
        return False
    try:
        strata = _validated_strata(result.strata)
    except (TypeError, ValueError):
        return False

    upper = result.upper
    if not _verify_witness(strata, upper) or upper.probability <= result.alpha:
        return False
    population = sum(s.population for s in strata)
    excluded = result.first_excluded
    if upper.total == population:
        return excluded is None
    return (
        excluded is not None
        and _verify_witness(strata, excluded)
        and excluded.total == upper.total + 1
        and excluded.probability <= result.alpha
    )
