"""Command-line workflows for offline inspection reports and certificates."""

import argparse
import os
import re
from contextlib import ExitStack
from fractions import Fraction
from importlib.resources import files
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional, Sequence

from .core import DEFAULT_ALPHA, AuditResult, Stratum, audit, validate_comparison_plans, validate_tolerance
from .display import nominal_percent, percent, risk_relation
from .exchange import certificate_text, read_certificate, read_plan, read_plan_file
from .report import render_report


def _decimal_alpha(value: str) -> Fraction:
    if re.fullmatch(r"0?\.[0-9]{1,12}", value) is None or Fraction(value) == 0:
        raise argparse.ArgumentTypeError("Use a decimal between 0 and 1 with up to 12 places.")
    return Fraction(value)


def _tolerance_count(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,7}", value) is None:
        raise argparse.ArgumentTypeError("Use a nonnegative integer count of up to seven digits.")
    return int(value)


def _verification_alpha(value: str) -> Fraction:
    if "/" not in value:
        return _decimal_alpha(value)
    if re.fullmatch(r"[0-9]{1,18}/[0-9]{1,18}", value):
        numerator, denominator = map(int, value.split("/"))
        if 0 < numerator < denominator:
            return Fraction(numerator, denominator)
    raise argparse.ArgumentTypeError(
        "Use a fraction between 0 and 1 with up to 18 digits per component."
    )


def _risk_label(value: Fraction) -> str:
    if value.denominator.bit_length() <= 1024:
        exact = str(value)
    else:
        exact = f"{value.numerator:#x}/{value.denominator:#x}"
    return f"{nominal_percent(value)} (exactly {exact})"


def _same_file(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except (FileNotFoundError, NotADirectoryError):
        return left.resolve() == right.resolve()


def _check_output_paths(paths: Sequence[Path], protected: Sequence[Path]) -> None:
    if any(_same_file(path, source) for path in paths for source in protected) or any(
        _same_file(left, right) for left, right in combinations(paths, 2)
    ):
        raise ValueError("Input plans and output destinations must be distinct files.")
    destinations = [path.resolve() for path in paths]
    if any(path in other.parents for path in destinations for other in destinations):
        raise ValueError("An output destination cannot be a parent directory of another output.")
    for path in paths:
        if path.is_dir():
            raise IsADirectoryError(f"Output destination is a directory: {path}")


def _open_private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _write_outputs(
    outputs: Sequence[tuple[Path, str]], *, protected: Sequence[Path] = ()
) -> None:
    paths = [path for path, _ in outputs]
    _check_output_paths(paths, protected)
    staged = []
    written = []
    with ExitStack() as stack:
        staging_directories = {}
        for path, text in outputs:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                parent = path.parent.stat()
                key = (parent.st_dev, parent.st_ino)
                if key not in staging_directories:
                    staging_directories[key] = Path(
                        stack.enter_context(TemporaryDirectory(prefix=".lotbound-", dir=path.parent))
                    )
                # Use the destination spellings on the same filesystem. Exclusive
                # creation catches collisions even when neither target exists yet.
                temporary = staging_directories[key] / path.name
                try:
                    with open(temporary, "x", encoding="utf-8", newline="\n", opener=_open_private) as file:
                        file.write(text)
                except FileExistsError as error:
                    raise ValueError("Output destinations must use distinct names on this filesystem.") from error
            except OSError as error:
                detail = error.strerror or str(error)
                raise OSError(f"Could not stage {path}: {detail}.") from error
            staged.append((path, temporary))

        _check_output_paths(paths, protected)
        for path, temporary in staged:
            try:
                os.replace(temporary, path)
            except OSError as error:
                detail = error.strerror or str(error)
                completed = f" Already written: {', '.join(map(str, written))}." if written else ""
                raise OSError(f"Could not replace {path}: {detail}.{completed}") from error
            written.append(path)


def _summary(result: AuditResult, tolerance: Optional[int] = None) -> None:
    population = sum(item.population for item in result.strata)
    sample = sum(item.sample for item in result.strata)
    confidence = nominal_percent(1 - result.alpha)
    upper = result.upper
    print(f"Population: {population:,} | Inspected: {sample:,} | Observed exceptions: 0")
    print(f"Upper bound: {upper.total:,} ({percent(Fraction(upper.total, population))})"
          f" at {confidence} nominal confidence")
    upper_risk = percent(upper.probability, approximate_prefix="about ")
    print(f"At upper bound: worst-case miss probability {upper_risk}, "
          f"{risk_relation(upper.probability, result.alpha)}.")
    excluded = result.first_excluded
    if excluded is None:
        print("Every feasible total survives at this risk threshold.")
    else:
        excluded_risk = percent(excluded.probability, approximate_prefix="about ")
        print(f"First excluded total: {excluded.total:,} "
              f"(worst-case miss probability {excluded_risk}, "
              f"{risk_relation(excluded.probability, result.alpha)})")
    print(f"Across repeated samples under the design, coverage is at least {confidence} "
          "when any finding gives the full-lot bound.")
    if tolerance is not None:
        within_limit = upper.total <= tolerance
        relation = "<=" if within_limit else ">"
        decision = "supported" if within_limit else "insufficient evidence"
        print(f"Tolerance decision: {decision} (upper bound {upper.total:,} {relation} {tolerance:,}).")


def _audit_file(args: argparse.Namespace) -> None:
    plan = read_plan_file(args.plan)
    tolerance = args.tolerance_count
    if tolerance is not None:
        validate_tolerance(tolerance, sum(item.population for item in plan))
    result = audit(plan, args.alpha)
    outputs = []
    if args.certificate:
        outputs.append((args.certificate, certificate_text(result)))
    if args.report:
        outputs.append((args.report, render_report(result, tolerance=tolerance)))
    _write_outputs(outputs, protected=(args.plan,))
    _summary(result, tolerance)


def _compare_files(args: argparse.Namespace) -> None:
    primary_plan = read_plan_file(args.primary)
    comparison_plan = read_plan_file(args.comparison)
    validate_comparison_plans(primary_plan, comparison_plan)
    tolerance = args.tolerance_count
    if tolerance is not None:
        validate_tolerance(tolerance, sum(item.population for item in primary_plan))
    primary = audit(primary_plan, args.alpha)
    comparison = audit(comparison_plan, args.alpha)
    if args.report:
        _write_outputs(
            [(args.report, render_report(primary, comparison=comparison, tolerance=tolerance))],
            protected=(args.primary, args.comparison),
        )
    print("Primary sample allocation")
    _summary(primary, tolerance)
    print()
    print("Comparison sample allocation")
    _summary(comparison, tolerance)


def _verify_file(args: argparse.Namespace) -> None:
    result = read_certificate(args.certificate)
    if args.alpha is not None and result.alpha != args.alpha:
        raise ValueError(f"Certificate alpha {_risk_label(result.alpha)} "
                         f"differs from expected alpha {_risk_label(args.alpha)}.")
    if args.plan and result.strata != read_plan_file(args.plan):
        raise ValueError("Certificate strata differ from the supplied plan.")
    print(f"Verified certificate: upper bound {result.upper.total:,}.")
    print(f"Risk threshold (alpha): {_risk_label(result.alpha)}.")
    if args.plan:
        print("Certificate strata match the supplied plan.")


def _demo(args: argparse.Namespace) -> None:
    data = files("lotbound").joinpath("data")
    with data.joinpath("warehouse-uneven.csv").open("r", encoding="utf-8", newline="") as source:
        uneven = audit(read_plan(source))
    with data.joinpath("warehouse-balanced.csv").open("r", encoding="utf-8", newline="") as source:
        balanced = audit(read_plan(source))
    population = sum(item.population for item in uneven.strata)
    inspected = sum(item.sample for item in uneven.strata)
    reference = audit([Stratum("Whole lot", population, inspected)], uneven.alpha)
    tolerance = population * 2 // 100
    report = render_report(
        uneven, comparison=balanced, synthetic=True, tolerance=tolerance, reference=reference
    )
    _write_outputs([
        (args.output / "report.html", report),
        (args.output / "uneven.json", certificate_text(uneven)),
        (args.output / "balanced.json", certificate_text(balanced)),
    ])
    print("Uneven warehouse allocation")
    _summary(uneven, tolerance)
    print()
    print("Proportional warehouse allocation")
    _summary(balanced, tolerance)
    print()
    print("Wrote report.html, uneven.json and balanced.json.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lotbound", description="Compute exact finite-lot bounds after zero findings."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("audit", help="Compute a bound from a zero-exception CSV plan.")
    run.add_argument("plan", type=Path)
    run.add_argument("--alpha", type=_decimal_alpha, default=DEFAULT_ALPHA,
                     help="risk threshold as an exact decimal (default: 0.05)")
    run.add_argument("--certificate", type=Path, help="write a JSON certificate")
    run.add_argument("--report", type=Path, help="write a self-contained HTML report")
    run.set_defaults(handler=_audit_file)
    compare = commands.add_parser("compare", help="Compare two zero-exception plans.")
    compare.add_argument("primary", type=Path)
    compare.add_argument("comparison", type=Path)
    compare.add_argument("--alpha", type=_decimal_alpha, default=DEFAULT_ALPHA,
                         help="shared risk threshold as an exact decimal (default: 0.05)")
    compare.add_argument("--report", type=Path, help="write a self-contained comparison report")
    compare.set_defaults(handler=_compare_files)
    for command in (run, compare):
        command.add_argument("--tolerance-count", type=_tolerance_count,
                             help="preset maximum acceptable number of exceptions in the lot")
    check = commands.add_parser("verify", help="Validate an exact JSON certificate.")
    check.add_argument("certificate", type=Path)
    check.add_argument("--plan", type=Path, help="verify that the certificate matches this CSV")
    check.add_argument("--alpha", type=_verification_alpha,
                       help="expected exact risk threshold, as a decimal or fraction")
    check.set_defaults(handler=_verify_file)
    sample = commands.add_parser("demo", help="Reproduce the bundled warehouse example.")
    sample.add_argument("--output", type=Path, default=Path("build"), help="output directory")
    sample.set_defaults(handler=_demo)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0
