# Exact upper bounds after zero findings

Let stratum `i` contain `N_i` units, with a fixed sample of `n_i` drawn without replacement and an unknown number `k_i` of exceptions. The strata form a complete partition of the lot, and samples are independent across strata.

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

## Reference checks

The checked-in base R fixture contains 33 probabilities calculated by enumerating admissible allocations and evaluating each with `stats::dhyper`. Pytest compares against those stored values with relative tolerance `3e-13` and requires exact agreement for zero. It also independently enumerates small samples to check coverage. [R hypergeometric reference](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/Hypergeometric.html).

From the repository root, run the separate regeneration check. It uses pinned R 4.5.2 in CI and compares the new values, columns, and ordered keys with the committed fixture.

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
PYTHONPATH=src python3 scripts/benchmark.py
```

The script prints its CPU identifier, Git revision when available, each wall time, and the median. The two audits each run five times at `alpha = 0.05`. The fixed-total query runs three times. Every case has one million population units.

Both runs used CPython 3.12.13 and a clean checkout of `58fc8ccb5a34c974f2750e09323d212d2ac201d0`, which identifies the solver and the benchmark script together. The Apple M4 Pro hosted both environments. The Ubuntu ARM64 guest reports CPU implementer `0x61` and part `0x000`. The archived stdout records every measurement and the full revision. [Ubuntu output](benchmarks/ubuntu-arm64-python-3.12.13.txt), [macOS output](benchmarks/macos-arm64-python-3.12.13.txt).

| Operation | Design | Ubuntu 24.04 ARM64 | macOS ARM64 |
| --- | --- | ---: | ---: |
| Audit, sparse | 4 strata, 250 sampled in total | 0.950 ms | 0.836 ms |
| Audit, dense | 125 strata, 500,000 sampled in total | 12.749 ms | 12.774 ms |
| Fixed-total query | 1 stratum, 500,000 sampled, 100,000 exceptions | 0.846 s | 0.660 s |

The fixed-total query returns an exact probability with a 137,849-bit numerator and a 245,880-bit denominator. The audit can skip many large combinations with the risk-threshold bound described above. Query time depends on the allocation, the size of the exact integers, and the Python build.

## License of examples

The warehouse CSVs, exhaustive test populations, and R fixture are distributed with the project under the MIT license. The fixture is regenerated from formulas, with two population and sample size pairs transcribed from the cited published examples.
