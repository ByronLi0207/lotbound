"""Profile deterministic report and certificate I/O on the local filesystem."""

import argparse
import csv
import subprocess
import sys
import tracemalloc
from fractions import Fraction
from pathlib import Path
from platform import machine, python_implementation, python_version, system
from tempfile import TemporaryDirectory

from benchmark import cpu_identifier, git_checkout, measure, os_release, print_timings
from lotbound import AuditResult, Stratum, audit, worst_case
from lotbound.cli import _write_outputs
from lotbound.exchange import (
    _CERTIFICATE_BYTES,
    _CSV_BYTES,
    certificate_text,
    read_certificate,
    read_plan_file,
)
from lotbound.report import render_report


TOTAL_UNITS = 1_000_000
STRATA_COUNT = 128
NAME_LENGTH = 64
TIMING_RUNS = 5
LARGE_EXACT_RUNS = 3
LARGE_TOTAL = 100_000


def write_plan(path):
    population, extra_units = divmod(TOTAL_UNITS, STRATA_COUNT)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("stratum", "population", "sample", "exceptions"))
        for index in range(STRATA_COUNT):
            name = f"Stratum {index + 1:03d} ".ljust(NAME_LENGTH, "X")
            units = population + (index < extra_units)
            writer.writerow((name, units, units // 2, 0))


def profile_phase(label, operation, *, runs=TIMING_RUNS):
    print(f"\n{label}", flush=True)
    result, durations = measure(operation, runs)
    print_timings(durations)
    tracemalloc.start()
    try:
        operation()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"  Peak traced Python allocations {peak:,} bytes.")
    return result


def profile_files(directory):
    plan = directory / "plan.csv"
    padded_plan = directory / "limit-plan.csv"
    report = directory / "report.html"
    certificate = directory / "certificate.json"
    padded = directory / "near-limit-certificate.json"
    write_plan(plan)
    print(f"Design {STRATA_COUNT} strata, {TOTAL_UNITS:,} units and {NAME_LENGTH}-character names.")
    print("Each stratum samples half its population rounded down. Alpha = 1/20.")
    print(f"Timing uses {TIMING_RUNS} untraced runs with ordinary filesystem caching.")
    print("Memory is peak traced Python allocation from one separate pass per phase.")
    print("The audit calculation and fixture generation are outside the measurements.")

    strata = profile_phase("CSV read and validation", lambda: read_plan_file(plan))
    # Empty lines exercise the CSV byte cap with exactly the same 128 data rows.
    padded_plan.write_bytes(plan.read_bytes().ljust(_CSV_BYTES, b"\n"))
    padded_strata = profile_phase(
        "Read and validate CSV at the byte cap with trailing empty lines",
        lambda: read_plan_file(padded_plan),
    )
    if padded_strata != strata:
        raise ValueError("The padded CSV differs from the original plan.")
    result = audit(strata, Fraction(1, 20))
    profile_phase(
        "Render and atomically write HTML",
        lambda: _write_outputs([(report, render_report(result))], protected=(plan,)),
    )
    profile_phase(
        "Serialize and atomically write certificate",
        lambda: _write_outputs([(certificate, certificate_text(result))], protected=(plan,)),
    )
    verified = profile_phase("Read, parse and verify certificate", lambda: read_certificate(certificate))
    if verified != result:
        raise ValueError("The generated certificate differs from the computed audit.")

    # Trailing JSON whitespace exercises near-cap I/O independently of arithmetic.
    padded.write_bytes(certificate.read_bytes().ljust(_CERTIFICATE_BYTES - 1024, b" "))
    verified = profile_phase(
        "Read, parse and verify near-cap certificate with trailing JSON whitespace",
        lambda: read_certificate(padded),
    )
    if verified != result:
        raise ValueError("The padded certificate differs from the computed audit.")
    print(
        f"\nPayload sizes in bytes. CSV {plan.stat().st_size:,}, padded CSV {padded_plan.stat().st_size:,}, "
        f"HTML {report.stat().st_size:,}, "
        f"certificate {certificate.stat().st_size:,}, padded certificate {padded.stat().st_size:,}."
    )


def profile_large_exact(directory):
    stratum = Stratum("Whole lot", TOTAL_UNITS, TOTAL_UNITS // 2)
    design = directory / "large-design.csv"
    design.write_bytes(
        f"stratum,population,sample\n{stratum.name},{stratum.population},{stratum.sample}\n".encode("ascii")
    )
    tolerance = LARGE_TOTAL - 1
    command = [sys.executable, "-m", "lotbound", "assess", str(design),
               "--alpha", "0.05", "--tolerance-count", str(tolerance)]
    print(f"Design one stratum, {stratum.population:,} units, and {stratum.sample:,} planned draws.")
    print(f"Assessment tolerance {tolerance:,}. First unacceptable count {LARGE_TOTAL:,}. Alpha = 1/20.")
    print(f"Timing uses {LARGE_EXACT_RUNS} untraced runs for each workload.")
    print("\nCLI assess, including process startup, CSV validation and human-readable output", flush=True)
    output, durations = measure(
        lambda: subprocess.check_output(command, stderr=subprocess.PIPE, text=True),
        LARGE_EXACT_RUNS,
    )
    if (f"First unacceptable count: {LARGE_TOTAL:,}." not in output
            or "If the inspection finds zero exceptions: supports tolerance." not in output):
        raise SystemExit("The measured CLI assessment did not produce the expected result.")
    print_timings(durations)
    print("  Verified the first unacceptable count and the supported decision.")

    strata = (stratum,)
    upper = worst_case(strata, LARGE_TOTAL)
    excluded = worst_case(strata, LARGE_TOTAL + 1)
    result = AuditResult(strata, excluded.probability, upper, excluded)
    certificate = directory / "large-exact.json"
    _write_outputs([(certificate, certificate_text(result))])
    print(f"\nUnpadded certificate size {certificate.stat().st_size:,} bytes.")
    print(f"Retained total {upper.total:,}. First excluded total {excluded.total:,}.")
    print("Certificate alpha equals the exact first-excluded miss probability.")
    for witness in (upper, excluded):
        risk = witness.probability
        print(
            f"  At {witness.total:,}, numerator {risk.numerator.bit_length():,} bits "
            f"and denominator {risk.denominator.bit_length():,} bits."
        )
    print("The verifier measures file read, JSON parsing and both exact probability checks.")
    print("Fixture creation is outside the timings. The memory pass tracks Python allocations.")
    verified = profile_phase(
        "Read, parse and verify the unpadded large-fraction certificate",
        lambda: read_certificate(certificate),
        runs=LARGE_EXACT_RUNS,
    )
    if verified != result:
        raise SystemExit("The verified large-fraction certificate differs from the computed fixture.")


def write_comparison_report(path):
    alpha = Fraction(1, 10**12)
    name = "S" * NAME_LENGTH
    primary = audit((Stratum(name, TOTAL_UNITS, 0),), alpha)
    census = audit((Stratum(name, TOTAL_UNITS, TOTAL_UNITS),), alpha)
    label = "W" * NAME_LENGTH
    report = render_report(
        primary, comparison=census, primary_label=label, comparison_label=label,
        tolerance=TOTAL_UNITS * 2 // 100,
    )
    _write_outputs([(path, report)])
    print("Wrote the stress comparison report.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--comparison-report", type=Path,
                      help="write the synthetic narrow-browser fixture instead of profiling")
    mode.add_argument("--large-exact", action="store_true",
                      help="profile CLI assessment and large-fraction certificate verification")
    args = parser.parse_args()
    if args.comparison_report is not None:
        write_comparison_report(args.comparison_report)
        return

    tracemalloc.stop()
    revision, status = git_checkout()
    print(f"{python_implementation()} {python_version()} on {system()} {machine()}")
    print(f"OS release {os_release()}")
    print(f"CPU {cpu_identifier()}")
    print(f"Git revision {revision}")
    print(f"Git checkout {status}")
    with TemporaryDirectory(prefix="lotbound-profile-") as directory:
        if args.large_exact:
            profile_large_exact(Path(directory))
        else:
            profile_files(Path(directory))


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("The profiling input, output or CLI operation failed.") from None
