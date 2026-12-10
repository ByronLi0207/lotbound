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

Run `lotbound verify certificate.json` to check feasibility, exact probabilities, allocation optimality, and the risk boundary. Verification prints the recorded risk threshold as a percentage and an exact fraction. To pin the threshold, pass a decimal with up to 12 places, such as `--alpha 0.05`, or copy the printed exact fraction, such as `--alpha 1/20` or a fraction with `0x` hexadecimal components. The `assess`, `audit`, and `compare` commands accept only the decimal form. Add `--plan plan.csv` to require the same ordered strata as the original plan.

Use `--alpha-file PATH` when the expected exact threshold is too long for a shell argument. The file is UTF-8, up to 2 MiB, and contains one value in the same form accepted by `--alpha`. Use `0x` notation for fraction components longer than 309 decimal digits. Surrounding whitespace is allowed. Supply one expected-alpha option. After following the [quickstart](guide.md#quickstart), a file containing the threshold from the inspection record can be used as follows.

```sh
printf '%s\n' '1/20' > build/agreed-alpha.txt
uv run --locked --no-dev lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha-file build/agreed-alpha.txt --tolerance-count 4 --json
```

Exit status 0 indicates a valid certificate that meets the supplied verification checks regardless of whether its bound supports the tolerance. To act on a tolerance, read `tolerance_met` from `verify --json`. An invalid certificate, malformed input, or mismatch with an expected value exits with status 2 and reports the problem on stderr.

The certificate embeds the supplied stratum names and population and sample counts. HTML reports show those names and counts as well. Use shareable labels if you plan to distribute either file.

## Decision record

Set the tolerance in the inspection record before drawing the sample. An optional decision record transfers that count alongside a version 1 certificate. The digest checks the integrity of the certificate bytes. The original inspection record establishes when the tolerance was set and how the sample and classifications were obtained.

The decision record is a UTF-8 JSON object up to 4 KiB with exactly three fields.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1` for the decision record format. |
| `tolerance_count` | Preset integer tolerance from zero through the lot size. |
| `certificate_sha256` | SHA-256 digest of the original certificate bytes, encoded as 64 lowercase hexadecimal characters. |

Pin the agreed plan, alpha, and tolerance independently from the inspection record. After following the [quickstart](guide.md#quickstart), run:

```sh
uv run --locked --no-dev lotbound verify build/inspection/certificate.json --decision build/inspection/decision.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

When both `--decision` and `--tolerance-count` are supplied, the counts must agree. Keep the certificate bytes unchanged for verification with the record. Reformatting the JSON changes its digest.

Evaluate a separate threshold by passing its count directly.

```sh
uv run --locked --no-dev lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 3 --json
```

For the example certificate, both invocations exit with status 0. The first reports `"tolerance_met": true` and the second reports `"tolerance_met": false`.

## Publish audit files

`audit --output-dir PATH` writes `certificate.json` and `report.html` together in a new directory. If you supply `--tolerance-count`, the directory also includes `decision.json`. Once all files are written, a single no-replace rename publishes the directory. A destination created before that rename, including an empty directory created during staging, is preserved.

The bundle uses `renameat2` with `RENAME_NOREPLACE` on Linux, `renamex_np` with `RENAME_EXCL` on macOS, and the native no-replace behavior of `os.rename` on Windows. If the platform, kernel, or destination filesystem lacks support for the required operation, bundle publication fails with status 2. Individual file outputs remain available.

To choose individual filenames, use `--certificate` and `--report`. Add `--decision PATH` to write the decision record when supplying both `--certificate` and `--tolerance-count`. LotBound stages all the requested files before replacing the destinations individually. If a replacement fails, the CLI reports which outputs already succeeded.

Supply the preset design with `audit --design design.csv` to check the names, populations, and fixed sample sizes against the recorded observations before calculating the bound or writing files. The design rows may be reordered. The certificate uses the observation CSV's row order, which `verify --plan` checks. Input plans, input designs, and output destinations must refer to distinct files when writing outputs. LotBound checks existing file identities, including hard links and filesystem-equivalent names. The staging step also checks for collisions between new output names.

## CLI JSON summaries

`lotbound audit --json` prints a JSON summary to stdout. `lotbound verify --json` prints the same fields plus `"certificate_valid": true` on success. Failed verification produces no JSON summary. `lotbound compare --json` prints an object with `primary` and `comparison` keys, each containing the same fields as the audit summary plus its `plan_id` (`"A"` or `"B"`) and display `label`. Requested files use their regular formats.

| Fields | Meaning |
| --- | --- |
| `population`, `sample`, `observed_exceptions` | Lot size, total fixed sample size, and zero observed exceptions. |
| `alpha`, `upper_miss_probability`, `first_excluded_miss_probability` | Exact fraction strings, or `null` for the miss probability of an absent first excluded count. Very large fractions use hexadecimal integer components. |
| `upper_bound`, `first_excluded` | Inclusive upper count and the first excluded count. The excluded count is `null` when the upper bound equals the lot size. |
| `tolerance_count`, `tolerance_met` | The preset integer tolerance and a Boolean indicating whether `upper_bound <= tolerance_count`. Both are `null` when no tolerance was supplied or read from a decision record. |

`lotbound assess --json` prints one design summary or, for two designs, an object with `primary` and `comparison` summaries and their `plan_id` fields. Each summary includes `population`, `sample`, the exact fraction string `alpha`, the integer `tolerance_count`, and the first unacceptable count `first_unacceptable` with its exact fraction string `maximum_miss_probability`. The Boolean `zero_findings_support_tolerance` indicates whether the risk is at or below alpha.

`worst_case_allocation` is an array in CSV row order with `stratum` and integer `exceptions` fields. It gives one hypothetical placement that attains the maximum miss probability, including zero allocations. Ties can change the displayed placement when rows are reordered. When the tolerance equals the lot size, the first unacceptable count, probability, and allocation are all `null`, and the decision is `true`.
