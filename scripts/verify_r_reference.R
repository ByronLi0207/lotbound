# Run from the repository root with Rscript --vanilla scripts/verify_r_reference.R.

main <- function() {
  if (getRversion() != "4.5.2") {
    stop("The reference check requires R 4.5.2.", call. = FALSE)
  }
  generated <- tempfile(fileext = ".csv")
  on.exit(unlink(generated), add = TRUE)
  rscript <- file.path(R.home("bin"), "Rscript")
  status <- system2(rscript, c("--vanilla", "scripts/reference.R", shQuote(generated)))
  if (status != 0L) {
    stop("R reference regeneration failed.", call. = FALSE)
  }

  tracked <- read.csv("tests/fixtures/r_boundaries.csv", colClasses = "character",
                      check.names = FALSE, row.names = NULL, fill = FALSE)
  fresh <- read.csv(generated, colClasses = "character",
                    check.names = FALSE, row.names = NULL, fill = FALSE)
  keys <- c("case", "population", "sample", "total")
  columns <- c(keys, "probability")
  if (!identical(names(tracked), columns) || !identical(names(fresh), columns)) {
    stop("R reference columns differ from the expected schema.", call. = FALSE)
  }
  if (nrow(tracked) == 0L || nrow(tracked) != nrow(fresh)) {
    stop("R reference row counts differ or are empty.", call. = FALSE)
  }
  if (!identical(tracked[keys], fresh[keys]) || anyDuplicated(tracked[keys]) != 0L) {
    stop("R reference keys differ in content or order, or are duplicated.", call. = FALSE)
  }

  expected <- suppressWarnings(as.numeric(tracked$probability))
  actual <- suppressWarnings(as.numeric(fresh$probability))
  probabilities <- c(expected, actual)
  if (any(!is.finite(probabilities) | probabilities < 0 | probabilities > 1)) {
    stop("R reference probabilities must be finite numbers in [0, 1].", call. = FALSE)
  }
  different <- which(abs(actual - expected) > 3e-13 * abs(expected))
  if (length(different)) {
    stop(sprintf("R reference probability differs at data row %d.", different[[1L]]),
         call. = FALSE)
  }
  cat(sprintf("Verified %d R reference rows at relative tolerance 3e-13.\n", nrow(tracked)))
}

main()
