# Python API

Import the following types and functions from `lotbound`.

| Call | Result |
| --- | --- |
| `Stratum(name, population, sample)` | A design record with a name, finite population size, and fixed sample size. |
| `audit(strata, alpha=Fraction(1, 20))` | An `AuditResult` with the design, exact `alpha`, an inclusive `upper` witness, and a `first_excluded` witness when a larger total exists. |
| `worst_case(strata, defects)` | A `Witness` for the maximum miss probability at a specified population-wide defect count. |
| `verify(result)` | A Boolean indicating whether the result's witnesses and exact threshold crossing are valid. |

A `Witness` contains the defect counts in input order (`defects`) and the maximum probability of observing zero exceptions at that allocation (`probability`, a `Fraction`). Its `total` property adds the counts. When all strata are unsampled, the upper witness covers the full population and `first_excluded` is `None`. At a tied allocation step, LotBound takes the earlier stratum in input order. The verifier accepts any allocation that attains the maximum.

Pass an iterable of 1 to 128 distinct strata. Each stratum needs a trimmed, printable name of 1 to 64 characters, a positive integer population, and an integer sample size between zero and its population inclusive. Total population must be at most 1,000,000. For `worst_case`, pass an integer defect count from zero through the total population.

The Python `alpha` accepts a `fractions.Fraction` or a string parseable as a fraction, such as `"0.05"` or `"1/20"`. The value must be strictly between zero and one. `audit` raises `TypeError` for unsupported alpha types or non-`Stratum` entries, and `ValueError` for invalid values or designs. `worst_case` raises `ValueError` for an invalid defect count. `verify` returns `False` for an invalid result.


## Assess a plan before inspection

If `T` is the largest acceptable count and `T < population`, evaluate the maximum chance of zero findings at `T + 1`.
A probability at or below `alpha` means the plan can establish that tolerance if the inspection finds zero exceptions. When `T` equals the lot size, no feasible exception count exceeds it, so there is no first unacceptable total to evaluate.
For a design that passes, this probability bounds the chance of a supporting decision for every unacceptable lot under the zero-finding rule. [Decision rule and example](method.md#assess-a-preset-tolerance).

```python
from fractions import Fraction

from lotbound import Stratum, worst_case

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
    miss = worst_case(strata, tolerance + 1).probability
    print(f"{label}: {float(100 * miss):.2f}%, meets risk limit = {miss <= alpha}")
```

The output is about **63.82%, False** and **1.65%, True**. The decision compares exact fractions.
