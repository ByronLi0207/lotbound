# Exact upper bounds after zero findings

Let stratum `i` contain `N_i` units, with a fixed sample of `n_i` drawn without replacement and an unknown number `k_i` of exceptions. Samples are independent across strata.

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

These runs used the calculation code at `9bdf99be6407` and the updated benchmark script. The Apple M4 Pro hosted both environments. The Ubuntu ARM64 guest reports CPU implementer `0x61` and part `0x000`.

| Operation | Design | Ubuntu 24.04 ARM64, CPython 3.12.13 | macOS ARM64, CPython 3.9.6 |
| --- | --- | ---: | ---: |
| Audit, sparse | 4 strata, 250 sampled in total | 0.858 ms | 1.308 ms |
| Audit, dense | 125 strata, 500,000 sampled in total | 12.662 ms | 20.274 ms |
| Fixed-total query | 1 stratum, 500,000 sampled, 100,000 exceptions | 0.676 s | 8.353 s |

<details>
<summary>Individual wall times in seconds</summary>

| Operation | Ubuntu | macOS |
| --- | --- | --- |
| Audit, sparse | 0.000943, 0.000858, 0.000834, 0.000885, 0.000816 | 0.001395, 0.001301, 0.001308, 0.001297, 0.001335 |
| Audit, dense | 0.012644, 0.012509, 0.012877, 0.012662, 0.013496 | 0.020318, 0.020274, 0.020342, 0.019966, 0.020109 |
| Fixed-total query | 0.635402, 0.676467, 0.757642 | 8.363699, 8.352696, 8.347971 |

</details>

The fixed-total query returns an exact probability with a 137,849-bit numerator and a 245,880-bit denominator. The audit can skip many large combinations with the risk-threshold bound described above. Query time depends on the allocation, the size of the exact integers, and the Python build.

## License of examples

The warehouse CSVs, exhaustive test populations, and R fixture are distributed with the project under the MIT license. The fixture is regenerated from formulas, with two population and sample size pairs transcribed from the cited published examples.
