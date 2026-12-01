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
