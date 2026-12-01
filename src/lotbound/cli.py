"""Command-line workflows for offline inspection reports and certificates."""

import argparse
import os
import re
from contextlib import suppress
from fractions import Fraction
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional, Sequence

from .core import DEFAULT_ALPHA, AuditResult, audit, validate_comparison
from .display import nominal_percent, percent, risk_relation
from .exchange import certificate_text, read_certificate, read_plan, read_plan_file
from .report import render_report


def _decimal_alpha(value: str) -> Fraction:
    if re.fullmatch(r"0?\.[0-9]{1,12}", value) is None or Fraction(value) == 0:
        raise argparse.ArgumentTypeError("Use a decimal between 0 and 1 with up to 12 places.")
    return Fraction(value)


def _write_outputs(outputs: dict[Path, str]) -> None:
    destinations = [path.resolve() for path in outputs]
    if any(path in other.parents for path in destinations for other in destinations):
        raise ValueError("An output destination cannot be a parent directory of another output.")
    for path in outputs:
        if path.is_dir():
            raise IsADirectoryError(f"Output destination is a directory: {path}")

    staged = {}
    written = []
    try:
        for path, text in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
            ) as handle:
                staged[path] = Path(handle.name)
                handle.write(text)
        for path, temporary in staged.items():
            try:
                os.replace(temporary, path)
            except OSError as error:
                detail = error.strerror or str(error)
                completed = f" Already written: {', '.join(map(str, written))}." if written else ""
                raise OSError(f"Could not replace {path}: {detail}.{completed}") from error
            written.append(path)
    finally:
        for temporary in staged.values():
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def _summary(result: AuditResult) -> None:
    population = sum(item.population for item in result.strata)
    sample = sum(item.sample for item in result.strata)
    confidence = nominal_percent(1 - result.alpha)
    upper = result.upper
    print(f"Population: {population:,} | Inspected: {sample:,} | Observed exceptions: 0")
    print(f"Upper bound: {upper.total:,} ({percent(Fraction(upper.total, population))})"
          f" at {confidence} confidence")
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


def _audit_file(args: argparse.Namespace) -> None:
    paths = [path.resolve() for path in (args.plan, args.certificate, args.report) if path]
    if len(set(paths)) != len(paths):
        raise ValueError("The plan, certificate and report must use distinct paths.")
    result = audit(read_plan_file(args.plan), args.alpha)
    outputs = {}
    if args.certificate:
        outputs[args.certificate] = certificate_text(result)
    if args.report:
        outputs[args.report] = render_report(result)
    _write_outputs(outputs)
    _summary(result)


def _compare_files(args: argparse.Namespace) -> None:
    if args.report and args.report.resolve() in {args.primary.resolve(), args.comparison.resolve()}:
        raise ValueError("The report must use a path distinct from both plans.")
    primary = audit(read_plan_file(args.primary), args.alpha)
    comparison = audit(read_plan_file(args.comparison), args.alpha)
    if args.report:
        _write_outputs({args.report: render_report(primary, comparison=comparison)})
    else:
        validate_comparison(primary, comparison)
    print("Primary sample allocation")
    _summary(primary)
    print()
    print("Comparison sample allocation")
    _summary(comparison)


def _verify_file(args: argparse.Namespace) -> None:
    result = read_certificate(args.certificate)
    if args.alpha is not None and result.alpha != args.alpha:
        raise ValueError(f"Certificate alpha {nominal_percent(result.alpha)} "
                         f"differs from expected alpha {nominal_percent(args.alpha)}.")
    if args.plan and result.strata != read_plan_file(args.plan):
        raise ValueError("Certificate strata differ from the supplied plan.")
    print(f"Verified certificate: upper bound {result.upper.total:,}.")
    print(f"Risk threshold (alpha): {nominal_percent(result.alpha)}.")
    if args.plan:
        print("Certificate strata match the supplied plan.")


def _demo(args: argparse.Namespace) -> None:
    data = files("lotbound").joinpath("data")
    with data.joinpath("warehouse-uneven.csv").open("r", encoding="utf-8", newline="") as source:
        uneven = audit(read_plan(source))
    with data.joinpath("warehouse-balanced.csv").open("r", encoding="utf-8", newline="") as source:
        balanced = audit(read_plan(source))
    _write_outputs({
        args.output / "report.html": render_report(uneven, comparison=balanced, synthetic=True),
        args.output / "uneven.json": certificate_text(uneven),
        args.output / "balanced.json": certificate_text(balanced),
    })
    print("Uneven warehouse allocation")
    _summary(uneven)
    print()
    print("Proportional warehouse allocation")
    _summary(balanced)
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
    check = commands.add_parser("verify", help="Validate an exact JSON certificate.")
    check.add_argument("certificate", type=Path)
    check.add_argument("--plan", type=Path, help="verify that the certificate matches this CSV")
    check.add_argument("--alpha", type=_decimal_alpha,
                       help="verify that the certificate matches this exact risk threshold")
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
