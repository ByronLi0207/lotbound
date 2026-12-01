# LotBound certificate, version 1

A certificate is a UTF-8 JSON file up to 2 MiB containing an object with exactly these fields. Both reading and serialization enforce the same byte limit.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `alpha` | Exact decision threshold as a fraction record. |
| `strata` | Ordered array of objects with `name`, `population`, and `sample`. All reported exception counts are zero by definition. |
| `upper` | Witness for the largest retained total. |
| `first_excluded` | Witness for the next total, or JSON `null` when the upper bound equals the entire population. |

Each witness contains `defects`, an array of integer counts in strata order, and `probability`, a fraction record. A fraction record has exactly two string fields, `numerator_hex` and `denominator_hex`. These are reduced, nonnegative lowercase hexadecimal integers without a prefix or leading zeroes. The denominator is strictly positive. Hexadecimal strings allow large exact integers to travel through JSON parsers without loss of precision. The witness total is the sum of its counts.

Run `lotbound verify certificate.json` to check feasibility, exact probabilities, allocation optimality, and the risk boundary. Verification prints the recorded risk threshold as a percentage and an exact fraction. To pin the threshold, pass a decimal such as `--alpha 0.05` or copy the printed fraction, such as `--alpha 1/20` or a fraction with `0x` hexadecimal components. Add `--plan plan.csv` to require the same ordered strata as the original plan.

Version 1 certificates omit the preset tolerance. Record the tolerance separately in the inspection record before drawing the sample. Use `--tolerance-count T` with `verify` to check whether the certified upper bound is at most the recorded tolerance. Preserve the source inspection record as evidence of the sampling and classification procedures.

The certificate embeds the supplied stratum names and population and sample counts. HTML reports show those names and counts as well. Use shareable labels if you plan to distribute either file.

When an audit writes both formats, LotBound prepares both files before replacing either destination. Each replacement is atomic. If a destination fails during replacement, the CLI reports which outputs already succeeded.

Input plans and output destinations must refer to distinct files. LotBound checks existing file identities, including hard links and filesystem-equivalent names. The staging step also checks for collisions between new output names.


## CLI JSON summaries

`lotbound audit --json` prints a JSON object to stdout. `lotbound compare --json` prints an object with `primary` and `comparison` keys, each containing the same summary fields and its own `label`. File outputs requested with `--certificate` and `--report` use their regular formats.

| Fields | Meaning |
| --- | --- |
| `population`, `sample`, `observed_exceptions` | Lot size, total fixed sample size, and zero observed exceptions. |
| `alpha`, `upper_miss_probability`, `first_excluded_miss_probability` | Exact fraction strings, or `null` for the miss probability of an absent first excluded count. Very large fractions use hexadecimal integer components. |
| `upper_bound`, `first_excluded` | Inclusive upper count and the first excluded count. The excluded count is `null` when the upper bound equals the lot size. |
| `tolerance_count`, `tolerance_met` | The preset integer tolerance and a Boolean indicating whether `upper_bound <= tolerance_count`. Both are `null` when no tolerance was supplied. |
