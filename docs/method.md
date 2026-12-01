# Exact upper bounds after zero findings

Let stratum `i` contain `N_i` units, with a fixed sample of `n_i` drawn uniformly at random without replacement and an unknown number `k_i` of exceptions. The strata form a complete partition of the lot, and samples are independent across strata.

For a given allocation `k`, the chance of missing all exceptions is

```text
P0(k) = product_i C(N_i - k_i, n_i) / C(N_i, n_i)
```

Take the binomial coefficient to be zero when there are too few conforming units to fill the sample. For a claimed population total `K`, maximize `P0(k)` over the feasible integer allocations with `sum(k) = K`. Call this maximum `P*(K)`. Every maximum can be attained by at least one allocation, and `P*(K)` is nonincreasing in `K`.

## Solve the allocation

Increasing `k_i` by one multiplies its term by `1 - n_i / (N_i - k_i)`. Up to the last positive multiplier, each stratum supplies an ordered sequence of costs `n_i / d` for `d = N_i, N_i - 1, ..., n_i + 1`. Costs increase weakly along each sequence. Choosing the `K` smallest costs maximizes the product of survival factors. These choices can be arranged as prefixes of the stratum sequences, so they correspond to a feasible allocation. Ties are resolved by input order.

The implementation selects by integer rank. Let `M = max(N_i)` and `q = M*M + 1`. Distinct ratios with denominators at most `M` differ by at least `1 / (M*M)`. Their integer buckets `floor(q * n_i / d)` therefore preserve order and exact ties. A bucket's cumulative count in one stratum follows by counting integer `d` values satisfying `q * n_i < (bucket + 1) * d`. Binary search finds the first bucket reaching `K`, then visits the boundary ties. Allocation selection takes `O(H log M)` arithmetic operations for `H` strata without materializing all candidate units. Exact combinations and large-integer arithmetic add a separate cost.

An unsampled stratum supplies zero-cost steps. A censused stratum supplies no positive-probability steps. If `K > sum(N_i - n_i)`, every placement yields zero miss probability. All allocations use integer counts and all decision probabilities are exact rational values.

## Invert and verify

In the zero-finding outcome, retain every total with `P*(K) > alpha`. The last retained total is the inclusive upper bound. Equality at `alpha` excludes the total. A binary search finds the boundary. During search, some candidates can be rejected cheaply using the rigorous inequality `P0(k) <= exp(-sum_i(n_i*k_i/N_i)) <= 2^(-sum_i(floor(n_i*k_i/N_i)))`. The two endpoint probabilities are still computed exactly.

To see the coverage of the rule, extend it to return the full population as the upper limit if any exception is observed. Under any true allocation with total above the zero-finding upper bound, failure to cover can occur only on zero findings. That event has probability at most `P*(K) <= alpha`. Discreteness can make coverage higher than the nominal level. The reported confidence level describes repeated samples under the design.

The verifier checks `sum(k)`, feasibility, and the exact probability of each endpoint. For a positive-probability placement, the largest chosen marginal cost must be no greater than the smallest unchosen marginal cost. Within-stratum monotonicity makes this sufficient for global optimality. The verifier then checks the consecutive totals and exact risk crossing. It uses the same combinatorial probability formula and independently checks optimality without rank selection.

## Assess a preset tolerance

For a tolerance `T` below the lot size, the plan passes the risk check when `P*(T + 1) <= alpha`. Its zero-finding upper bound is then at most `T`. Under the decision rule that requires zero findings to support `T`, an unacceptable lot with true allocation `k` and total `K >= T + 1` receives a supporting decision with probability `P0(k) <= P*(K) <= P*(T + 1) <= alpha`.

For an acceptable lot, the chance of zero findings is still `P0(k)` at its actual allocation. In the [small example design](../examples/design.csv) with tolerance 4, putting all four exceptions in Back leaves a single conforming unit for the one Back draw. Zero findings then occur with probability `1/5`. Putting all four exceptions in Front leaves only one conforming unit for four Front draws, so zero findings have probability zero. The same plan passes the risk check at 5% because `P*(5) = 1/25`.

In the [unsampled variant](../examples/design-unsampled.csv), Back receives no draws. At tolerance 4 the first unacceptable count is 5, and putting all five exceptions in Back yields `P*(5) = 1`. Zero findings under that design give insufficient evidence for the tolerance. The revised plan draws one from Back. Now the maximum at five exceptions places four in Back and one in Front, giving `P*(5) = (1/5) * (1/5) = 1/25`. [Compare the two designs before sampling](../README.md#check-an-unsampled-stratum).

## Reference checks

The checked-in base R fixture contains 33 probabilities calculated by enumerating admissible allocations and evaluating each with `stats::dhyper`. Pytest compares against those stored values with relative tolerance `3e-13` and requires exact agreement for zero. It also independently enumerates small samples to check coverage. [R hypergeometric reference](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/Hypergeometric.html).

From the repository root, run the separate regeneration check with R 4.5.2. The script requires this exact version locally and in CI and compares the new values, columns, and ordered keys with the committed fixture.

```sh
Rscript --vanilla scripts/verify_r_reference.R
```

To write regenerated data to a file for inspection, run `Rscript --vanilla scripts/reference.R <output.csv>` with your chosen output path.

Gross and Frankel's section III uses population sizes 1,000 and 2,000 with two allocations of 600 draws. The displayed risk here is from independent R enumeration, rounded for the table.

| Draws | Last retained | Maximum miss chance there | First excluded | Maximum miss chance there |
| --- | ---: | ---: | ---: | ---: |
| 200 and 400 | 13 | 5.464571% | 14 | 4.367268% |
| 100 and 500 | 28 | 5.014054% | 29 | 4.498205% |

The paper prints counts of 14 and 28. The first is the first excluded count under its stated rule. In the second design, 28 still has a maximum miss probability above 5%, so 29 is the first excluded count. [Gross and Frankel, 1988, section III](https://www.asasrms.org/Proceedings/papers/1988_134.pdf#page=4).

The broader stratified inference framework maximizes exact probabilities over allocations. Related zero-hit products and decreasing marginal factors also appear in work on stratified election audits. LotBound applies this structure to fixed-size samples and unweighted binary units. [Wendell and Schmee, 1996](https://doi.org/10.1080/01621459.1996.10476950), [Higgins, Rivest and Stark, 2011](https://doi.org/10.2202/2151-7509.1031).

## Reproduce the performance measurements

Run this standard-library benchmark from the repository root.

```sh
PYTHONPATH=src python3 scripts/benchmark.py --context native
```

For a guest run, use `--context virtual-machine` with `--host-os`, `--host-cpu`, and `--virtualization` to record the actual host and virtualization layer. The script records OS release, execution context, CPU, checkout status, Git revision when available, each wall time, and the median. The two audits each run five times at `alpha = 0.05`. The fixed-total query runs three times. Each case has one million population units.

All three runs used clean checkouts of `17be748a3565062d6e061b4c4ebc5742695f7ab4`. The macOS 27.2.1 host has an Apple M4 Pro and 14 logical CPUs. The Ubuntu 24.04.5 ARM64 guest runs under Apple Virtualization through Lima with one logical CPU. The two CPython 3.12.13 runs use a common interpreter version, and the native macOS run on CPython 3.9.6 measures the minimum supported Python series. [Ubuntu 3.12 output](benchmarks/ubuntu-arm64-python-3.12.13.txt), [macOS 3.12 output](benchmarks/macos-arm64-python-3.12.13.txt), [macOS 3.9 output](benchmarks/macos-arm64-python-3.9.6.txt).

| Operation | Design | Ubuntu ARM64, Python 3.12.13 | macOS ARM64, Python 3.12.13 | macOS ARM64, Python 3.9.6 |
| --- | --- | ---: | ---: | ---: |
| Audit, sparse | 4 strata, 250 sampled in total | 0.842 ms | 0.849 ms | 1.340 ms |
| Audit, dense | 125 strata, 500,000 sampled in total | 12.689 ms | 12.792 ms | 20.145 ms |
| Fixed-total query | 1 stratum, 500,000 sampled, 100,000 exceptions | 0.647 s | 0.642 s | 8.435 s |

The fixed-total query returns an exact probability with a 137,849-bit numerator and a 245,880-bit denominator. The audit can skip many large combinations with the risk-threshold bound described above. Query time depends on the allocation, the size of the exact integers, and the Python build.

On the same Ubuntu guest and CPython 3.12.13, a clean checkout of `cafec77994dfd3d6dd2a1a458109570bf077cbb7` gave medians of 0.860 ms for the sparse audit, 13.112 ms for the dense audit, and 0.655 s for the fixed-total query. [Raw solver rerun](benchmarks/ubuntu-arm64-python-3.12.13-cafec779-solver.txt).

## Profile input, report output, and verification

Run the I/O profile from the repository root.

```sh
PYTHONPATH=src python3 scripts/profile_io.py
```

The measured fixture has **128 strata, 1,000,000 units, and 64-character names**. The profile includes the regular files and the same valid data padded to the CSV byte limit or near the certificate byte limit. Measurements used a clean checkout of `4e7c3407c651c435b3e526f30639f5073147654e` on Ubuntu 24.04.5 ARM64 with CPython 3.12.13. [Raw profile output](benchmarks/ubuntu-arm64-python-3.12.13-io.txt).

| Phase | File size | Median wall time | Peak traced Python allocations |
| --- | ---: | ---: | ---: |
| CSV read and validation | 9,893 bytes | 0.252 ms | 135,910 bytes |
| Same CSV padded with blank lines | 131,072 bytes | 6.024 ms | 655,649 bytes |
| Render and atomically write HTML | 91,268 bytes | 0.873 ms | 464,175 bytes |
| Serialize and atomically write certificate | 20,908 bytes | 0.385 ms | 135,320 bytes |
| Read, parse, and verify certificate | 20,908 bytes | 0.409 ms | 2,101,990 bytes |
| Read, parse, and verify certificate padded with JSON whitespace | 2,096,128 bytes | 2.274 ms | 4,192,970 bytes |

Wall times use five untraced runs with ordinary filesystem caching. Memory uses a separate `tracemalloc` pass for each phase and counts traced Python allocations during that operation. Fixture generation and the audit calculation are outside these measurements.

The six I/O phases were rerun on the Ubuntu guest with CPython 3.12.13 at `cafec77994dfd3d6dd2a1a458109570bf077cbb7`. Reading and verifying the ordinary certificate took a median of 0.353 ms, and the same certificate padded with JSON whitespace took 2.503 ms. [Raw I/O rerun](benchmarks/ubuntu-arm64-python-3.12.13-cafec779-io.txt).

### Profile CLI assessment and large-fraction verification

```sh
PYTHONPATH=src python3 scripts/profile_io.py --large-exact
```

Both workloads use one stratum of 1,000,000 units with 500,000 planned draws. Each workload is timed three times without tracing. The assessment launches the real `lotbound assess` CLI with tolerance 99,999 and `alpha = 1/20`. The wall time includes interpreter startup, reading the design CSV, computing the exact maximum miss probability at 100,000 exceptions, and generating the default human-readable decision.

The verification workload reads an unpadded 288,285-byte certificate that retains 100,000 exceptions and first excludes 100,001. For this synthetic certificate, alpha is the exact miss probability at 100,001, so equality establishes the exclusion. Both reduced witness denominators are 245,880 bits. The measured call parses the JSON and recomputes both exact witness probabilities. Fixture creation is outside the timings. A separate `tracemalloc` run records peak Python allocations during verification.

A clean Ubuntu 24.04.5 ARM64 guest checkout of `cafec77994dfd3d6dd2a1a458109570bf077cbb7` with CPython 3.12.13 gave median wall times of **0.675 s** for the CLI assessment and **1.367 s** for the large-fraction certificate verification. Verification peaked at 3,726,747 traced Python bytes. [Raw large-exact profile](benchmarks/ubuntu-arm64-python-3.12.13-cafec779-large-exact.txt).

## License of examples

The warehouse CSVs, exhaustive test populations, and R fixture are distributed with the project under the MIT license. The fixture is regenerated from formulas, with two population and sample size pairs transcribed from the cited published examples.
