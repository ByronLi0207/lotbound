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

Run `lotbound verify certificate.json` to check feasibility, exact probabilities, allocation optimality, and the risk boundary. Successful verification prints the recorded `alpha` as a percentage and a reduced exact fraction. Very large stored fractions use hexadecimal integer components to keep the representation exact. Add `--plan plan.csv` to require the same ordered strata as the original plan. Add `--alpha 0.05` or `--alpha 1/20` to require the same exact risk threshold. Verification accepts decimals with up to 12 places and fractions with up to 18 digits in each component. Both checks can be used together. A certificate attests to the calculation for its stated inputs. Preserve the source inspection record separately if you need evidence of how units were selected and classified.

The certificate embeds the supplied stratum names and population and sample counts. HTML reports show those names and counts as well. Use shareable labels if you plan to distribute either file.

When an audit writes both formats, LotBound prepares both files before replacing either destination. Each replacement is atomic. If a destination fails during replacement, the CLI reports which outputs already succeeded.

Input plans and output destinations must refer to distinct files. LotBound checks existing file identities, including hard links and filesystem-equivalent names. The staging step also checks for collisions between new output names.
