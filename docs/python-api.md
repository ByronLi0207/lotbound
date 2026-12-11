# Python API

Import the following types and functions from `lotbound`.

A `Witness` gives one worst-case placement of a given number of exceptions and the chance that the sample misses them all.

| Call | Result |
| --- | --- |
| `Stratum(name, population, sample)` | One group in the sampling plan, with its name, population size, and fixed sample size. |
| `assess(strata, tolerance_count, alpha=Fraction(1, 20))` | An `AssessmentResult` with the exact miss risk and worst-case placement at the first count above the tolerance. |
| `audit(strata, alpha=Fraction(1, 20))` | An `AuditResult` with the design, exact `alpha`, an inclusive `upper` witness, and a `first_excluded` witness when a larger total exists. |
| `worst_case(strata, defects)` | A `Witness` for the maximum miss probability at a specified population-wide defect count. |
| `verify(result)` | A Boolean indicating whether the result's witnesses and exact threshold crossing are valid. |

The `defects` field lists the exception counts in input order. The `probability` field stores the exact miss chance as a `Fraction`. The `total` property adds the counts. When all strata are unsampled, the upper witness covers the full population and `first_excluded` is `None`. At a tied allocation step, LotBound takes the earlier stratum in input order. The verifier accepts any allocation that attains the maximum.

Pass an iterable of 1 to 128 distinct strata. Each stratum needs a trimmed, printable name of 1 to 64 characters, a positive integer population, and an integer sample size between zero and its population inclusive. Total population must be at most 1,000,000. For `worst_case`, pass an integer defect count from zero through the total population.

The Python `alpha` accepts a `fractions.Fraction` or a string parseable as a fraction, such as `"0.05"` or `"1/20"`. The value must be strictly between zero and one. `assess` and `audit` raise `TypeError` for unsupported alpha types or non-`Stratum` entries, and `ValueError` for invalid values or designs. `assess` requires an integer tolerance from zero through the lot size. `worst_case` raises `ValueError` for an invalid defect count. `verify` returns `False` for an invalid result.


## Assess a plan before inspection

The result records the validated `strata`, exact `alpha`, and `tolerance_count`. For a tolerance `T` below the lot size, `first_unacceptable` holds the witness for `T + 1` exceptions. The plan passes the risk check when that miss chance is at most `alpha`, and `zero_findings_support_tolerance` is true. At a full-lot tolerance, `first_unacceptable` is `None` and `zero_findings_support_tolerance` is true.

When the plan passes the risk check, the chance that the sample finds no exceptions in any lot above the tolerance is at most the miss chance at `T + 1`. [Decision rule and example](method.md#assess-a-preset-tolerance).

```python
from fractions import Fraction

from lotbound import Stratum, assess

populations = (4_000, 3_000, 2_000, 1_000)
alpha = Fraction(1, 20)
tolerance = 200
for label, samples in (
    ("Uneven", (120, 60, 18, 2)),
    ("Proportional", (80, 60, 40, 20)),
):
    strata = [
        Stratum(f"Zone {i}", population, sample)
        for i, (population, sample) in enumerate(zip(populations, samples), start=1)
    ]
    result = assess(strata, tolerance, alpha)
    assert result.first_unacceptable is not None
    miss = result.first_unacceptable.probability
    print(f"{label}: {float(100 * miss):.2f}%, meets risk limit = "
          f"{result.zero_findings_support_tolerance}")
```

The output is about **63.82%, False** and **1.65%, True**. The decision compares exact fractions.
