# Exact upper bounds after zero findings

Each unit in the lot belongs to exactly one group, called a stratum. Let stratum `i` contain `N_i` units, with a fixed sample of `n_i` drawn uniformly at random without replacement and an unknown number `k_i` of exceptions. Samples are independent across strata.

For a given allocation `k`, the chance of missing all exceptions is

```text
P0(k) = product_i C(N_i - k_i, n_i) / C(N_i, n_i)
```

Take the binomial coefficient to be zero when there are too few conforming units to fill the sample. For a claimed population total `K`, maximize `P0(k)` over the feasible integer allocations with `sum(k) = K`. Call this maximum `P*(K)`. Every maximum can be attained by at least one allocation, and `P*(K)` is nonincreasing in `K`.

## Solve the allocation

Increasing `k_i` by one multiplies its term by `1 - n_i / (N_i - k_i)`. Up to the last positive multiplier, each stratum supplies an ordered sequence of costs `n_i / d` for `d = N_i, N_i - 1, ..., n_i + 1`. Costs increase weakly along each sequence. Choosing the `K` smallest costs maximizes the product of survival factors. These choices can be arranged as prefixes of the stratum sequences, so they correspond to a feasible allocation. Ties are resolved by input order.

LotBound finds a worst-case placement without listing individual units. [Implementation details](#implementation).

An unsampled stratum supplies zero-cost steps. A censused stratum supplies no positive-probability steps. If `K > sum(N_i - n_i)`, every placement yields zero miss probability. All allocations use integer counts and all decision probabilities are exact rational values.

## Invert and verify

If the sample finds no exceptions, keep every total with `P*(K) > alpha`, where `alpha` is the risk threshold. The largest such total is the upper bound. Equality at `alpha` excludes the total. LotBound calculates the reported miss probabilities exactly.

To see the coverage of the rule, extend it to return the full population as the upper limit if any exception is observed. Under any true allocation with total above the zero-finding upper bound, failure to cover can occur only on zero findings. That event has probability at most `P*(K) <= alpha`. Because exception counts are whole numbers, coverage can be higher than the nominal confidence level. The reported confidence level describes repeated samples under the design.

The verifier checks the reported bound against this rule. [Verification details](#verification).

## Assess a preset tolerance

For a tolerance `T` below the lot size, the plan passes the risk check when `P*(T + 1) <= alpha`. If the sample finds no exceptions, the upper bound is then at most `T`. In any lot with more than `T` exceptions, the chance that the sample finds none is at most `P*(T + 1)`. For a placement `k` with total `K >= T + 1`, this follows from `P0(k) <= P*(K) <= P*(T + 1) <= alpha`.

For an acceptable lot, the chance of zero findings is still `P0(k)` at its actual allocation. In the [small example design](../examples/design.csv) with tolerance 4, putting all four exceptions in Back leaves a single conforming unit for the one Back draw. Zero findings then occur with probability `1/5`. Putting all four exceptions in Front leaves only one conforming unit for four Front draws, so zero findings have probability zero. The same plan passes the risk check at 5% because `P*(5) = 1/25`.

In the [unsampled variant](../examples/design-unsampled.csv), Back receives no draws. At tolerance 4 the first unacceptable count is 5, and putting all five exceptions in Back yields `P*(5) = 1`. Zero findings under that design give insufficient evidence for the tolerance. The revised plan draws one from Back. Now the maximum at five exceptions places four in Back and one in Front, giving `P*(5) = (1/5) * (1/5) = 1/25`. [Compare the two designs before sampling](guide.md#check-an-unsampled-stratum).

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

The paper prints counts of 14 and 28. The first is the first excluded count under its stated rule. In the second design, 28 still has a maximum miss probability above 5%, so 29 is the first excluded count. [Gross and Frankel, 1988, section III](https://storage.googleapis.com/www.asasrms.org/Proceedings/papers/1988_134.pdf#page=4).

The broader stratified inference framework maximizes exact probabilities over allocations. Related zero-hit products and decreasing marginal factors also appear in work on stratified election audits. LotBound applies this structure to fixed-size samples and unweighted binary units. [Wendell and Schmee, 1996](https://www.jstor.org/stable/2291677), [Higgins, Rivest and Stark, 2011](https://www.stat.berkeley.edu/~stark/Preprints/higginsRivestStark11.pdf).

## License of examples

The warehouse CSVs, exhaustive test populations, and R fixture are distributed with the project under the MIT license. The fixture is regenerated from formulas, with two population and sample size pairs transcribed from the cited published examples.

## For maintainers

### Implementation

The implementation selects by integer rank. Let `M = max(N_i)` and `q = M*M + 1`. Distinct ratios with denominators at most `M` differ by at least `1 / (M*M)`. Their integer buckets `floor(q * n_i / d)` therefore preserve order and exact ties. A bucket's cumulative count in one stratum follows by counting integer `d` values satisfying `q * n_i < (bucket + 1) * d`. Binary search finds the first bucket reaching `K`, then visits the boundary ties. Allocation selection takes `O(H log M)` arithmetic operations for `H` strata without materializing all candidate units. Exact combinations and large-integer arithmetic add a separate cost.

A binary search finds the upper bound. During the search, LotBound can exclude some totals using `P0(k) <= exp(-sum_i(n_i*k_i/N_i)) <= 2^(-sum_i(floor(n_i*k_i/N_i)))`. It computes the exact miss probability at the upper bound and at the next total if there is one.

### Verification

The verifier checks `sum(k)`, feasibility, and the exact probability of each endpoint. For a positive-probability placement, the largest chosen marginal cost must be no greater than the smallest unchosen marginal cost. Within-stratum monotonicity makes this sufficient for global optimality. The verifier then checks the consecutive totals and exact risk crossing. It uses the same combinatorial probability formula and independently checks optimality without rank selection.
