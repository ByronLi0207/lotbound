"""Run from the repository root with PYTHONPATH=src python scripts/benchmark.py."""

from fractions import Fraction
from platform import machine, python_implementation, python_version, system
from statistics import median
from time import perf_counter

from lotbound import Stratum, audit, worst_case


ALPHA = Fraction(1, 20)
AUDIT_RUNS = 5
QUERY_RUNS = 1


def measure(operation, runs):
    durations = []
    for _ in range(runs):
        start = perf_counter()
        result = operation()
        durations.append(perf_counter() - start)
    return result, median(durations)


def main():
    print(f"{python_implementation()} {python_version()} on {system()} {machine()}", flush=True)
    sparse = tuple(
        Stratum(f"Zone {index}", 250_000, sample)
        for index, sample in enumerate((25, 50, 75, 100), 1)
    )
    dense = tuple(Stratum(f"Lot {index}", 8_000, 4_000) for index in range(1, 126))
    designs = (
        ("Million-unit sparse audit", sparse, "4 strata of 250,000 with samples of 25, 50, 75 and 100"),
        ("Many-stratum dense audit", dense, "125 strata of 8,000 with 4,000 sampled per stratum"),
    )
    for name, strata, setting in designs:
        print(f"\n{name}\n  {setting}. Alpha = {ALPHA}.", flush=True)
        result, seconds = measure(lambda: audit(strata, alpha=ALPHA), AUDIT_RUNS)
        print(f"  Median wall time {seconds:.6f} s over {AUDIT_RUNS} runs.")
        print(
            f"  Upper count {result.upper.total:,}. "
            f"First excluded {result.first_excluded.total:,}."
        )

    print(
        "\nFixed-total worst-case query\n"
        "  1 stratum of 1,000,000 with 500,000 sampled. K = 100,000.",
        flush=True,
    )
    strata = (Stratum("Lot", 1_000_000, 500_000),)
    witness, seconds = measure(lambda: worst_case(strata, 100_000), QUERY_RUNS)
    print(f"  Median wall time {seconds:.6f} s over {QUERY_RUNS} run.")
    numerator_bits = witness.probability.numerator.bit_length()
    denominator_bits = witness.probability.denominator.bit_length()
    print(
        f"  Exact probability uses a {numerator_bits:,}-bit numerator "
        f"and {denominator_bits:,}-bit denominator."
    )


if __name__ == "__main__":
    main()
