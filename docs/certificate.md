# LotBound certificates

A certificate is a UTF-8 JSON file up to 2 MiB. It lists the sampling groups, called strata, in order and records the exact risk threshold. It includes witnesses for checking the bound. Each witness gives one worst-case placement of exceptions and the chance that the sample misses them all. If you set an exception limit, the certificate records it.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `3` for an inspection archive, `2` with a preset tolerance, or `1` without one. |
| `alpha` | Exact decision threshold as a fraction record. |
| `strata` | Ordered array of objects with `name`, `population`, and `sample`. All reported exception counts are zero by definition. |
| `upper` | Witness for the count at the upper bound. |
| `first_excluded` | Witness for the next total, or JSON `null` when the upper bound equals the entire population. |
| `tolerance_count` | Preset integer tolerance from zero through the lot size. Present in versions 2 and 3. |
| `inspection` | Receiving inspection details. Present in version 3. |

Each witness contains `defects`, an array of integer counts in strata order, and `probability`, a fraction record. A fraction record has exactly two string fields, `numerator_hex` and `denominator_hex`. These are reduced, nonnegative lowercase hexadecimal integers without a prefix or leading zeroes. The denominator is strictly positive. Hexadecimal strings allow large exact integers to travel through JSON parsers without loss of precision. The witness total is the sum of its counts.

Run `lotbound verify certificate.json` to check feasibility, exact probabilities, allocation optimality, and the risk boundary. Use `verify --details` to print the recorded risk threshold as a percentage and exact fraction. To pin the threshold, pass a decimal with up to 12 places, such as `--alpha 0.05`, or copy the printed exact fraction, such as `--alpha 1/20` or a fraction with `0x` hexadecimal components. The `assess`, `audit`, and `compare` commands accept only the decimal form. Add `--plan plan.csv` to check stratum names, population counts, and sample counts. CSV row order can differ.

## Verify with a threshold file

Use `--alpha-file PATH` when the expected exact threshold is too long for a shell argument. The file is UTF-8, up to 2 MiB, and contains one value in the same form accepted by `--alpha`. Use `0x` notation for fraction components longer than 309 decimal digits. Surrounding whitespace is allowed. Supply one expected-alpha option. After following the [quickstart](guide.md#quickstart), write the threshold from the inspection record and verify the certificate.

```sh
printf '%s\n' '1/20' > build/agreed-alpha.txt
lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha-file build/agreed-alpha.txt --tolerance-count 4 --json
```

Exit status 0 indicates a valid certificate that meets the supplied verification checks regardless of whether its bound supports the tolerance. To act on a tolerance, read `tolerance_met` from `verify --json`. An invalid certificate, malformed input, or mismatch with an expected value exits with status 2 and reports the problem on stderr.

The certificate embeds the supplied stratum names and population and sample counts. HTML reports show those names and counts as well. Use shareable labels if you plan to distribute either file.

## Preset tolerance

Set the tolerance in the inspection record before drawing the sample. `audit --tolerance-count T` stores that limit in the certificate for later verification. The original inspection record establishes when it was set and how the sample and classifications were obtained.

Pass `verify --tolerance-count T` to check that the recorded tolerance matches the original inspection record. For a version 1 certificate without a stored limit, pass the count from the original inspection record to evaluate the bound.

## Receiving inspection archives

`archive` writes a version 3 certificate. Its `inspection` object stores the receipt number (`receipt_no`), part number (`part_no`), inspection item (`inspection_item`), ISO date (`inspection_date`), and measurement unit (`measurement_unit`). It records the input checklist, design, and results by filename (`checklist_file`, `design_file`, and `results_file`). `checklist_sha256` is the lowercase hexadecimal checksum of the checklist bytes. `draw_seed` is an integer stored as text to keep all digits.

`verify` checks the metadata format and the exact bound. Compare the receipt and seed with the signed-off inspection record and the checksum with the saved checklist. [Receiving archive example](case-receiving.md#archive-a-receiving-inspection).

## Publish audit files

`audit --output-dir PATH` saves `certificate.json` and `report.html` together in a new folder. LotBound leaves any existing file or folder at that path intact. If the system or drive does not support saving the files together this way, the command exits with status 2.

Use `--certificate` and `--report` to pick filenames and save the files separately. If a file fails to save, LotBound reports which files it already saved.

Supply the preset design with `audit --design design.csv`. LotBound checks that group names, group sizes, and planned sample sizes match the inspection counts before it calculates the bound or saves results. The design rows can be in a different order. The certificate lists exception counts in the same order as the inspection CSV. Use distinct files for the plan, design, and outputs.

## CLI JSON summaries

`lotbound audit --json` prints a JSON summary to stdout. `lotbound verify --json` prints the same fields plus `"certificate_valid": true` on success. Failed verification produces no JSON summary. `lotbound compare --json` prints an object with `primary` and `comparison` keys, each containing the same fields as the audit summary plus its `plan_id` (`"A"` or `"B"`) and display `label`. Requested files use their regular formats.

If the sample has any recorded exceptions, `audit --json` exits with status 1. It prints the exception count and `null` for the bounds and writes no result files.

| Fields | Meaning |
| --- | --- |
| `population`, `sample`, `observed_exceptions` | Lot size, total fixed sample size, and the recorded number of exceptions. |
| `alpha`, `upper_miss_probability`, `first_excluded_miss_probability` | Exact fraction strings, or `null` for the miss probability of an absent first excluded count. Very large fractions use hexadecimal integer components. |
| `upper_bound`, `first_excluded` | Inclusive upper count and the first excluded count. The excluded count is `null` when the upper bound equals the lot size. |
| `tolerance_count`, `tolerance_met` | The preset integer tolerance and a Boolean indicating whether `upper_bound <= tolerance_count`. Both are `null` when the tolerance is absent. If the sample has any recorded exceptions, `tolerance_met` is `null`. |

`lotbound assess --json` prints one design summary or, for two designs, an object with `primary` and `comparison` summaries and their `plan_id` fields. Each summary includes `population`, `sample`, the exact fraction string `alpha`, the integer `tolerance_count`, and the first unacceptable count `first_unacceptable` with its exact fraction string `maximum_miss_probability`. The Boolean `zero_findings_support_tolerance` indicates whether the risk is at or below alpha.

`worst_case_allocation` is an array in CSV row order with `stratum` and integer `exceptions` fields. It gives one hypothetical placement that attains the maximum miss probability, including zero allocations. Ties can change the displayed placement when rows are reordered. When the tolerance equals the lot size, the first unacceptable count, probability, and allocation are all `null`, and the decision is `true`.

## For maintainers

LotBound stages all bundle files before publishing the folder with one no-replace rename. That rename preserves any destination created during staging, including an empty directory. It uses `renameat2` with `RENAME_NOREPLACE` on Linux, `renamex_np` with `RENAME_EXCL` on macOS, and the native no-replace behavior of `os.rename` on Windows.

For individual files, LotBound stages all the requested files before replacing their destinations one at a time. It checks for existing files with the same identity, including hard links and filesystem-equivalent names. Staging also checks for collisions between new output names.
