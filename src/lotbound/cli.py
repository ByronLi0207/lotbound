"""Command-line workflows for offline inspection reports and certificates."""

import argparse
import os
import re
from decimal import Decimal, localcontext
from fractions import Fraction
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional, Sequence

from .core import AuditResult, audit
from .exchange import certificate_text, read_certificate, read_plan, read_plan_file
from .report import render_report


def _decimal_alpha(value: str) -> Fraction:
    if re.fullmatch(r"0?\.[0-9]{1,12}", value) is None or Fraction(value) == 0:
        raise argparse.ArgumentTypeError("Use a decimal between 0 and 1 with up to 12 places.")
    return Fraction(value)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                            dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(text)
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _display_percent(ratio: Fraction) -> str:
    with localcontext() as context:
        context.prec = 16
        return f"{Decimal(ratio.numerator) * 100 / Decimal(ratio.denominator):.9g}%"


def _summary(result: AuditResult) -> None:
    population = sum(item.population for item in result.strata)
    sample = sum(item.sample for item in result.strata)
    confidence = _display_percent(1 - result.alpha)
    print(f"Population: {population:,} | Inspected: {sample:,} | Observed exceptions: 0")
    print(f"Upper bound: {result.upper.total:,} ({_display_percent(Fraction(result.upper.total, population))})"
          f" at {confidence} confidence")
    excluded = result.first_excluded
    if excluded is None:
        print("Every feasible total survives at this risk threshold.")
    else:
        print(f"First excluded total: {excluded.total:,} "
              f"(worst-case miss probability {_display_percent(excluded.probability)})")


def _audit_file(args: argparse.Namespace) -> None:
    paths = [path.resolve() for path in (args.plan, args.certificate, args.report) if path]
    if len(set(paths)) != len(paths):
        raise ValueError("The plan, certificate and report must use distinct paths.")
    result = audit(read_plan_file(args.plan), args.alpha)
    if args.certificate:
        _write_text(args.certificate, certificate_text(result))
    if args.report:
        _write_text(args.report, render_report(result))
    _summary(result)


def _verify_file(args: argparse.Namespace) -> None:
    result = read_certificate(args.certificate)
    if args.plan and result.strata != read_plan_file(args.plan):
        raise ValueError("Certificate strata differ from the supplied plan.")
    print(f"Verified certificate: upper bound {result.upper.total:,}.")
    if args.plan:
        print("Certificate strata match the supplied plan.")


def _demo(args: argparse.Namespace) -> None:
    data = files("lotbound").joinpath("data")
    with data.joinpath("warehouse-uneven.csv").open("r", encoding="utf-8", newline="") as source:
        uneven = audit(read_plan(source))
    with data.joinpath("warehouse-balanced.csv").open("r", encoding="utf-8", newline="") as source:
        balanced = audit(read_plan(source))
    _write_text(args.output / "report.html", render_report(uneven, comparison=balanced))
    _write_text(args.output / "uneven.json", certificate_text(uneven))
    _write_text(args.output / "balanced.json", certificate_text(balanced))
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
    run.add_argument("--alpha", type=_decimal_alpha, default=Fraction(1, 20),
                     help="risk threshold as an exact decimal (default: 0.05)")
    run.add_argument("--certificate", type=Path, help="write a JSON certificate")
    run.add_argument("--report", type=Path, help="write a self-contained HTML report")
    run.set_defaults(handler=_audit_file)
    check = commands.add_parser("verify", help="Validate an exact JSON certificate.")
    check.add_argument("certificate", type=Path)
    check.add_argument("--plan", type=Path, help="verify that the certificate matches this CSV")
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
