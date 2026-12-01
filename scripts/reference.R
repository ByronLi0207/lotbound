# Reproduce independent reference values using the base R hypergeometric PMF.
# Usage: Rscript scripts/reference.R tests/fixtures/r_boundaries.csv
args <- commandArgs(trailingOnly = TRUE)
stopifnot(length(args) == 1)

reference <- function(label, sizes, draws, totals) {
  grid <- expand.grid(lapply(sizes, function(size) 0:min(size, max(totals))))
  cases <- rowSums(grid)
  rows <- lapply(totals, function(total) {
    candidates <- grid[cases == total, , drop = FALSE]
    probabilities <- apply(candidates, 1L, function(defects) {
      prod(dhyper(0L, defects, sizes - defects, draws))
    })
    data.frame(case = label, population = paste(sizes, collapse = ";"),
               sample = paste(draws, collapse = ";"), total = total,
               probability = sprintf("%.17g", max(probabilities)))
  })
  do.call(rbind, rows)
}

values <- rbind(
  reference("census_and_sparse", c(5L, 5L), c(5L, 1L), 0:6),
  reference("unsampled_and_census", c(3L, 7L), c(0L, 7L), 0:4),
  reference("three_strata", c(9L, 7L, 5L), c(2L, 3L, 0L), 0:12),
  reference("gross_frankel_proportional", c(1000L, 2000L), c(200L, 400L), 12:15),
  reference("gross_frankel_uneven", c(1000L, 2000L), c(100L, 500L), 27:30)
)
write.table(values, file = args[[1L]], sep = ",", quote = FALSE,
            row.names = FALSE, eol = "\n")
cat(sprintf("Wrote %d reference probabilities with %s\n",
            nrow(values), R.version.string))
