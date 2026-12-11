"""Command-line workflows for offline inspection reports and certificates."""

import argparse
import csv
import errno
import json
import os
import re
from contextlib import ExitStack
from fractions import Fraction
from functools import partial
from hashlib import sha256
from importlib.resources import files
from io import StringIO
from itertools import combinations
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import Callable, Iterable, Optional, Sequence

from .core import (
    DEFAULT_ALPHA, AssessmentResult, AuditResult, Stratum, assess, audit,
    validate_comparison_plans, validate_tolerance,
)
from .display import configure_console_output, largest_exception_allocation, nominal_percent, percent, risk_relation
from .exchange import (
    ARCHIVE_LABELS, ArchiveRecord, _CERTIFICATE_BYTES, _LotColumn, _StrataColumns, _read_text, certificate_text,
    read_audit_inputs, read_audit_record, read_design_file, read_observations_file,
    read_plan, read_plan_file, read_population_file,
)
from .handoff import publish_audit_directory
from .inspection import (
    OBSERVATION_COLUMNS, RESULT_COLUMNS, UNIT_COLUMNS, draw_checklist, read_frame_populations, read_receipt_details,
    tally_checklist, tally_results,
)
from .planner import plan_sample
from .reconcile import reconcile_receiving, reconcile_weekly_exports
from .report import render_report, render_weekly_handoff, validate_plan_label
from .roster import reconcile_serials, review_weekly_serials
from .weekly import weekly_handoff, weekly_unit_cell, weekly_unit_tables


class _StoreOnce(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        seen = getattr(namespace, "_seen_preset_options", ())
        if self.dest in seen:
            raise argparse.ArgumentError(self, "pass this option only once")
        namespace._seen_preset_options = (*seen, self.dest)
        setattr(namespace, self.dest, values)


def _decimal_alpha(value: str) -> Fraction:
    if re.fullmatch(r"0?\.[0-9]{1,12}", value) is None or Fraction(value) == 0:
        raise argparse.ArgumentTypeError("Use a decimal between 0 and 1 with up to 12 places.")
    return Fraction(value)


def _tolerance_count(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,7}", value) is None:
        raise argparse.ArgumentTypeError("Use a nonnegative integer count of up to seven digits.")
    return int(value)


def _column_mapping(value: str, *, fields: tuple[str, ...] = OBSERVATION_COLUMNS) -> dict[str, str]:
    field_list = f"{', '.join(fields[:-1])} or {fields[-1]}"
    syntax = (
        f"Use comma-separated field=header pairs for {field_list}. "
        f'Quote the entire pair for a header with a comma, for example "{fields[-2]}=Count, checked".'
    )
    try:
        pairs = next(csv.reader([value], skipinitialspace=True, strict=True))
    except csv.Error as error:
        raise argparse.ArgumentTypeError(f"Invalid column mapping ({error}). {syntax}") from None
    if not pairs:
        raise argparse.ArgumentTypeError("Supply at least one field=header mapping.")
    mapping = {}
    for number, pair in enumerate(pairs, start=1):
        field, _, header = pair.partition("=")
        field, header = field.strip().casefold(), header.strip()
        if field not in fields or not header:
            raise argparse.ArgumentTypeError(f"Invalid mapping pair {number}. {syntax}")
        if field in mapping:
            raise argparse.ArgumentTypeError(f"Map {field!r} only once.")
        mapping[field] = header
    return mapping


def _print_input_columns(columns: dict[str, str]) -> None:
    if columns:
        mapping = ", ".join(f"{field}={header!r}" for field, header in columns.items())
        print(f"Input columns: {mapping}.")


def _verification_alpha(value: str) -> Fraction:
    if "/" not in value:
        return _decimal_alpha(value)
    base = None
    if len(value) <= _CERTIFICATE_BYTES:
        if re.fullmatch(r"[0-9]{1,309}/[0-9]{1,309}", value):
            base = 10
        elif re.fullmatch(r"0[xX][0-9a-fA-F]+/0[xX][0-9a-fA-F]+", value):
            base = 16
    if base is not None:
        numerator, denominator = (int(component, base) for component in value.split("/"))
        if 0 < numerator < denominator:
            return Fraction(numerator, denominator)
    raise argparse.ArgumentTypeError(
        "Use a fraction between 0 and 1 with decimal or 0x hexadecimal integer components."
    )


def _verification_alpha_file(path: Path) -> Fraction:
    try:
        return _verification_alpha(_read_text(path, _CERTIFICATE_BYTES).strip())
    except UnicodeDecodeError as error:
        raise ValueError(f"Invalid alpha file {path}: expected UTF-8 text.") from error
    except (argparse.ArgumentTypeError, ValueError) as error:
        raise ValueError(f"Invalid alpha file {path}: {error}") from error


def _exact_fraction(value: Fraction) -> str:
    if value.denominator.bit_length() <= 1024:
        return str(value)
    return f"{value.numerator:#x}/{value.denominator:#x}"


def _risk_label(value: Fraction) -> str:
    return f"{nominal_percent(value)} (exactly {_exact_fraction(value)})"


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
    outputs: Sequence[tuple[Path, str]], *, protected: Sequence[Path] = (),
    publish: Optional[Callable[[Path, Path], None]] = None,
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
        publish = os.replace if publish is None else publish
        for path, temporary in staged:
            try:
                publish(temporary, path)
            except OSError as error:
                detail = error.strerror or str(error)
                completed = f" Already written: {', '.join(map(str, written))}." if written else ""
                raise OSError(f"Could not replace {path}: {detail}.{completed}") from error
            written.append(path)


def _audit_verdict(upper: int, tolerance: Optional[int]) -> str:
    if tolerance is None:
        return "Zero exceptions found."
    if upper <= tolerance:
        return "Zero findings support the exception limit."
    return "Zero findings provide insufficient evidence for the exception limit."


def _summary_json(result: AuditResult, tolerance: Optional[int]) -> dict:
    excluded = result.first_excluded
    return {
        "population": sum(item.population for item in result.strata),
        "sample": sum(item.sample for item in result.strata),
        "observed_exceptions": 0,
        "alpha": _exact_fraction(result.alpha),
        "upper_bound": result.upper.total,
        "upper_miss_probability": _exact_fraction(result.upper.probability),
        "first_excluded": excluded.total if excluded is not None else None,
        "first_excluded_miss_probability": (
            _exact_fraction(excluded.probability) if excluded is not None else None
        ),
        "tolerance_count": tolerance,
        "tolerance_met": result.upper.total <= tolerance if tolerance is not None else None,
    }


def _assessment_json(result: AssessmentResult) -> dict:
    witness = result.first_unacceptable
    allocation = (
        [
            {"stratum": stratum.name, "exceptions": count}
            for stratum, count in zip(result.strata, witness.defects)
        ]
        if witness is not None else None
    )
    return {
        "population": sum(item.population for item in result.strata),
        "sample": sum(item.sample for item in result.strata),
        "alpha": _exact_fraction(result.alpha),
        "tolerance_count": result.tolerance_count,
        "first_unacceptable": witness.total if witness is not None else None,
        "maximum_miss_probability": _exact_fraction(witness.probability) if witness is not None else None,
        "worst_case_allocation": allocation,
        "zero_findings_support_tolerance": result.zero_findings_support_tolerance,
    }


def _print_assessment(
    result: AssessmentResult, path: Path, *, details: bool, exact_risk: bool
) -> None:
    population = sum(item.population for item in result.strata)
    sample = sum(item.sample for item in result.strata)
    if result.zero_findings_support_tolerance:
        print("Zero findings would support the exception limit.")
    else:
        print("Zero findings would provide insufficient evidence for the exception limit.")
    print(f"Population: {population:,} | Planned sample: {sample:,} | Tolerance: {result.tolerance_count:,}")
    print(f"Review the planned sample counts in {path}.")
    if not (details or exact_risk):
        return
    risk_label = _risk_label(result.alpha) if exact_risk else nominal_percent(result.alpha)
    print(f"Risk threshold (alpha): {risk_label}.")
    witness = result.first_unacceptable
    if witness is None:
        print("No unacceptable total exists because the tolerance is the full lot size.")
    else:
        risk = witness.probability
        print(f"First unacceptable count: {witness.total:,}.")
        print(f"Maximum miss probability: {percent(risk, approximate_prefix='about ')} "
              f"({risk_relation(risk, result.alpha)}).")
        if exact_risk:
            print(f"Exact maximum miss probability: {_exact_fraction(risk)}.")
        print("Worst-case placement at this count:")
        for stratum, count in zip(result.strata, witness.defects):
            print(f"  {stratum.name}: {count:,}")


def _plan_difference(
    first: Sequence[Stratum], second: Sequence[Stratum], fields: Sequence[str]
) -> str:
    remaining = {item.name: (row, item) for row, item in enumerate(first, start=1)}
    for row, item in enumerate(second, start=1):
        match = remaining.pop(item.name, None)
        if match is None:
            return f"Column 'stratum': {item.name!r} is only in the second input (data row {row})."
        other_row, other = match
        for field in fields:
            left, right = getattr(other, field), getattr(item, field)
            if left != right:
                return (f"Stratum {item.name!r}, column {field!r}: {left} in the first input, {right} in the second "
                        f"(data rows {other_row} and {row}).")
    if remaining:
        row, item = next(iter(remaining.values()))
        return f"Column 'stratum': {item.name!r} is only in the first input (data row {row})."
    return "Check the stratum names and counts in both inputs."


def _check_comparison_files(
    first: Sequence[Stratum], second: Sequence[Stratum], first_path: Path, second_path: Path
) -> None:
    try:
        validate_comparison_plans(first, second)
    except ValueError as error:
        detail = _plan_difference(first, second, ("population",))
        raise ValueError(
            f"{first_path} and {second_path}: {error} {detail} Use two files for the same lot."
        ) from None


def _assess_file(args: argparse.Namespace) -> None:
    primary = read_design_file(args.design)
    comparison = read_design_file(args.comparison) if args.comparison else None
    if comparison is not None:
        _check_comparison_files(primary, comparison, args.design, args.comparison)
    first = assess(primary, args.tolerance_count, args.alpha)
    if comparison is None:
        if args.json_output:
            print(json.dumps(_assessment_json(first)))
        else:
            _print_assessment(first, args.design, details=args.details, exact_risk=args.exact_risk)
        return

    second = assess(comparison, args.tolerance_count, args.alpha)
    if args.json_output:
        print(json.dumps({
            "primary": {"plan_id": "A", **_assessment_json(first)},
            "comparison": {"plan_id": "B", **_assessment_json(second)},
        }))
    else:
        print("Plan A")
        _print_assessment(first, args.design, details=args.details, exact_risk=args.exact_risk)
        print("\nPlan B")
        _print_assessment(second, args.comparison, details=args.details, exact_risk=args.exact_risk)


def _plan_sample_file(args: argparse.Namespace) -> None:
    if args.from_frame:
        populations = read_frame_populations(args.populations, columns=args.frame_columns)
    else:
        if args.frame_columns:
            raise ValueError("--frame-columns requires --from-frame for plan.")
        populations = read_population_file(args.populations)
    result = plan_sample(populations, args.tolerance_count, args.alpha)
    if args.design_out is not None:
        rows = ((s.name, s.population, s.sample) for s in result.strata)
        design = _workflow_csv(("stratum", "population", "sample"), rows)
        _write_outputs([(args.design_out, design)], protected=[args.populations])

    population = sum(s.population for s in result.strata)
    sample = sum(s.sample for s in result.strata)
    print(f"Minimum sample: {sample:,} of {population:,} units for a limit of {result.tolerance_count:,} exceptions.")
    if args.design_out is not None:
        print(f"Review the planned sample counts in {args.design_out}.")
    if args.design_out is None or args.details:
        print("Sample by stratum:")
        for stratum in result.strata:
            print(f"  {stratum.name}: {stratum.sample:,}")
    if not args.details:
        return
    print(f"Risk threshold (alpha): {_risk_label(result.alpha)}.")
    witness = result.first_unacceptable
    if witness is None:
        print("No unacceptable total exists because the tolerance is the full lot size.")
    else:
        risk = percent(witness.probability, approximate_prefix="about ")
        relation = risk_relation(witness.probability, result.alpha)
        print(f"Maximum miss probability at {witness.total:,} exceptions: {risk} ({relation}).")


def _workflow_csv(
    header: Sequence[str], rows: Iterable[Sequence[object]], *, lineterminator: str = "\n",
) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator=lineterminator)
    writer.writerow(header)
    if lineterminator == "\n":
        # Python 3.9's writer otherwise leaves bare carriage returns unquoted.
        quoted_writer = csv.writer(output, lineterminator=lineterminator, quoting=csv.QUOTE_ALL)
        for row in rows:
            row_writer = quoted_writer if any(isinstance(cell, str) and "\r" in cell for cell in row) else writer
            row_writer.writerow(row)
    else:
        writer.writerows(rows)
    return output.getvalue()


def _publish_new_workflow_csv(staged: Path, path: Path, label: str) -> None:
    try:
        try:
            os.link(staged, path)
            return
        except OSError as error:
            if error.errno not in {errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.EINVAL}:
                raise

        # Filesystems without hard links still support exclusive creation.
        with staged.open("rb") as source:
            destination = open(path, "xb", opener=_open_private)
            try:
                with destination:
                    copyfileobj(source, destination)
            except OSError:
                path.unlink(missing_ok=True)
                raise
    except FileExistsError as error:
        raise ValueError(f"{label} already exists: {path}. Choose a new --output path.") from error


def _kept_unit_columns(labels: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    column_labels = tuple(label.strip() for label in labels)
    columns = tuple(label.casefold() for label in column_labels)
    if any(not label.isprintable() for label in column_labels):
        raise ValueError("--keep-column requires a nonblank, printable CSV header.")
    if len(set(UNIT_COLUMNS + columns)) != len(UNIT_COLUMNS) + len(columns):
        raise ValueError("--keep-column requires distinct headers outside lot_id, stratum and unit_id.")
    return column_labels, columns


def _draw_file(args: argparse.Namespace) -> None:
    column_labels, columns = _kept_unit_columns(args.keep_column)
    lot, population, counts, units = draw_checklist(
        args.frame, args.design, args.seed, keep_columns=columns, frame_columns=args.frame_columns,
    )
    _write_outputs(
        [(args.output, _workflow_csv(UNIT_COLUMNS + column_labels, units))], protected=(args.frame, args.design),
        publish=lambda staged, path: _publish_new_workflow_csv(staged, path, "Checklist"),
    )
    sample = sum(count for _, count in counts)
    print(f"Checklist ready for lot {lot}: {sample:,} of {population:,} units.")
    print(f"Share {args.output} with the inspection team.")
    if args.details:
        print(f"Seed: {args.seed}. Generator: Python Mersenne Twister with a partial Fisher-Yates shuffle.")
        print("Sample by stratum:")
        for name, count in counts:
            print(f"  {name}: {count:,}")


def _tally_file(args: argparse.Namespace) -> None:
    if args.keep_column and not args.exceptions_only:
        raise ValueError("tally --keep-column requires --exceptions-only.")
    column_labels, columns = _kept_unit_columns(args.keep_column)
    lot, rows, exception_rows = tally_checklist(
        args.checklist, args.results, args.design, result_columns=args.result_columns,
        pass_fail=args.pass_fail, exceptions_only=args.exceptions_only, keep_columns=columns,
    )
    header = OBSERVATION_COLUMNS
    output_rows: Iterable[Sequence[object]] = rows
    label = "Inspection counts"
    if args.exceptions_only:
        header = (*UNIT_COLUMNS, *column_labels)
        output_rows = exception_rows
        label = "Inspection exceptions"
    elif args.include_lot_id:
        if lot is None:
            raise ValueError(f"{args.checklist}: Use a checklist with at least one selected unit to include its lot ID.")
        header = ("lot_id", *header)
        output_rows = ((lot, *row) for row in rows)
    _write_outputs(
        [(args.output, _workflow_csv(header, output_rows))],
        protected=(args.checklist, args.results, args.design),
        publish=lambda staged, path: _publish_new_workflow_csv(staged, path, f"{label} file"),
    )
    inspected = sum(sample for _, _, sample, _ in rows)
    findings = sum(exceptions for _, _, _, exceptions in rows)
    lot_label = f" for lot {lot}" if lot is not None else ""
    if findings:
        print("Exceptions found. Follow your inspection procedure.")
    finding_label = "exception" if findings == 1 else "exceptions"
    print(f"Inspection reconciled{lot_label}: {inspected:,} units checked, {findings:,} {finding_label}.")
    print(f"{label} written to {args.output}.")
    if args.details:
        print("Results by stratum:")
        for name, population, sample, exceptions in rows:
            exception_label = "exception" if exceptions == 1 else "exceptions"
            print(f"  {name}: {sample:,} of {population:,} checked, {exceptions:,} {exception_label}")


def _summary(
    result: AuditResult, tolerance: Optional[int], *, details: bool, next_step: Optional[str] = None,
    compact: bool = False,
) -> None:
    population = sum(item.population for item in result.strata)
    sample = sum(item.sample for item in result.strata)
    confidence = nominal_percent(1 - result.alpha)
    upper = result.upper
    print(_audit_verdict(upper.total, tolerance))
    if compact and next_step is not None:
        print(next_step)
    limit = f" | Limit: {tolerance:,}" if tolerance is not None else ""
    print(f"Upper bound: {upper.total:,} ({percent(Fraction(upper.total, population))})"
          f" at {confidence} nominal confidence{limit}")
    print(f"Inspected: {sample:,} of {population:,} units")
    key = largest_exception_allocation(result) if details or not compact else None
    if key is not None:
        stratum, count = key
        print(f"One worst-case placement puts {count:,} exceptions in {stratum.name}, "
              f"where {stratum.sample:,} of {stratum.population:,} units were inspected.")
    if not compact and next_step is not None:
        print(next_step)
    if not details:
        return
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


def _audit_file(args: argparse.Namespace) -> int:
    tolerance = args.tolerance_count
    if args.output_dir and (args.certificate or args.report):
        raise ValueError("--output-dir cannot be combined with --certificate or --report.")
    if args.design_columns is not None and args.design is None:
        raise ValueError("--design-columns requires --design.")
    columns = _StrataColumns(args.columns or {})
    protected = (args.plan,)
    observed_lot = None
    if args.design is None:
        plan, findings = read_observations_file(args.plan, observation_columns=columns)
    else:
        observed_lot = _LotColumn(args.plan)
        design_columns = (
            _StrataColumns(args.design_columns, option="--design-columns") if args.design_columns is not None else None
        )
        plan, findings, design = read_audit_inputs(
            args.plan, args.design, observation_columns=columns, design_columns=design_columns,
            observed_lot=observed_lot,
        )
        if set(plan) != set(design):
            detail = _plan_difference(plan, design, ("population", "sample"))
            raise ValueError(
                f"Observed plan {args.plan} does not match preset design {args.design}. "
                f"{detail} Check both files against the inspection records."
            )
        protected += (args.design,)
    population = sum(item.population for item in plan)
    if tolerance is not None:
        validate_tolerance(tolerance, population)
    input_columns = {"input_columns": columns.used} if columns.used else {}
    if findings:
        sample = sum(item.sample for item in plan)
        if args.json_output:
            print(json.dumps({
                "population": population,
                "sample": sample,
                "observed_exceptions": findings,
                "alpha": _exact_fraction(args.alpha),
                "upper_bound": None,
                "upper_miss_probability": None,
                "first_excluded": None,
                "first_excluded_miss_probability": None,
                "tolerance_count": tolerance,
                "tolerance_met": None,
                **input_columns,
            }))
        else:
            print("Exceptions found. Follow your inspection procedure.")
            print("No upper bound was computed. The exact method requires zero observed exceptions.")
            print(f"Inspected: {sample:,} of {population:,} units")
            print(f"Recorded exceptions: {findings:,}. Review {args.plan} with the inspection record.")
            _print_input_columns(columns.used)
        return 1
    report_path = args.output_dir / "report.html" if args.output_dir else args.report
    lot_id = None
    if report_path is not None and observed_lot is not None and observed_lot.first is not None:
        location, lot_id = observed_lot.first
        if not lot_id.isprintable():
            raise ValueError(f"{location}: Enter a lot ID using printable characters.")
    result = audit(plan, args.alpha)
    if args.output_dir:
        certificate = certificate_text(result, tolerance)
        report = render_report(result, tolerance=tolerance, lot_id=lot_id)
        try:
            publish_audit_directory(args.output_dir, certificate, report)
        except FileExistsError as error:
            if os.fspath(args.output_dir) not in (error.filename, error.filename2):
                raise
            raise ValueError(
                f"Audit output directory already exists: {args.output_dir}. Choose a new --output-dir path."
            ) from error
    else:
        outputs = []
        if args.certificate:
            outputs.append((args.certificate, certificate_text(result, tolerance)))
        if args.report:
            outputs.append((args.report, render_report(result, tolerance=tolerance, lot_id=lot_id)))
        _write_outputs(outputs, protected=protected)
    if args.json_output:
        print(json.dumps({**_summary_json(result, tolerance), **input_columns}))
    else:
        next_step = f"Open {report_path}." if report_path else f"Review the inspection counts in {args.plan}."
        _summary(result, tolerance, details=args.details, next_step=next_step)
        _print_input_columns(columns.used)
    return 0


def _checklist_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(64 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _archive_file(args: argparse.Namespace) -> int:
    checklist_hash = _checklist_hash(args.checklist)
    lot, rows = tally_results(args.checklist, args.results, args.design)
    if _checklist_hash(args.checklist) != checklist_hash:
        raise ValueError(f"{args.checklist}: Checklist changed during reconciliation. Retry with a saved copy.")
    receipt = read_receipt_details(args.inspection_record, lot)
    plan = tuple(Stratum(name, count, sample) for name, count, sample, _ in rows)
    population = sum(item.population for item in plan)
    inspected = sum(item.sample for item in plan)
    tolerance = args.tolerance_count
    validate_tolerance(tolerance, population)
    findings = sum(exceptions for _, _, _, exceptions in rows)
    if findings:
        print("Exceptions found. Follow your inspection procedure.")
        print(f"Inspected: {inspected:,} of {population:,} units")
        print(f"Recorded exceptions: {findings:,}. Review {args.results} with the inspection record.")
        return 1

    archive = ArchiveRecord(
        **receipt, checklist_file=args.checklist.name, checklist_sha256=checklist_hash,
        draw_seed=str(args.seed), design_file=args.design.name, results_file=args.results.name,
    )
    result = audit(plan, args.alpha)
    receipt_columns = [(key, label) for key, label in ARCHIVE_LABELS if key in receipt]
    header = (
        "Decision", *(label for _, label in receipt_columns),
        "Lot Size (units)", "Inspected (units)", "Upper Bound (units)",
        "Exception Limit (units)", "Nominal Confidence (%)",
    )
    summary_row = (
        _audit_verdict(result.upper.total, tolerance), *(receipt[key] for key, _ in receipt_columns),
        population, inspected, result.upper.total, tolerance,
        nominal_percent(1 - result.alpha).removesuffix("%"),
    )
    summary = "\ufeff" + _workflow_csv(header, [summary_row], lineterminator="\r\n")
    publish_audit_directory(
        args.output_dir, certificate_text(result, tolerance, archive=archive),
        render_report(result, tolerance=tolerance, archive=archive),
        summary=summary,
    )
    _summary(
        result, tolerance, details=args.details, compact=True,
        next_step=f"Archive written to {args.output_dir} (summary.csv, report.html, certificate.json).",
    )
    return 0


def _reconcile_file(args: argparse.Namespace) -> None:
    output_format = args.output.suffix.casefold()
    if output_format not in (".csv", ".html"):
        raise ValueError(f"{args.output}: Choose a .csv or .html output file.")
    if args.serials:
        inputs = (args.sample_list, args.station)
        conclusion, metadata, columns, rows = reconcile_serials(*inputs)
        title = "Frozen sample reconciliation"
        caption = "Serials by inspection"
    else:
        inputs = (args.wms, args.station, args.plan)
        conclusion, metadata, columns, rows = reconcile_receiving(*inputs)
        title = "Receiving export reconciliation"
        caption = "Reconciliation by pallet"
    if output_format == ".csv":
        text = "\ufeff" + _workflow_csv(columns, rows, lineterminator="\r\n")
    else:
        text = render_weekly_handoff(
            conclusion, metadata, columns, rows,
            title=title, caption=caption,
        )
    _write_outputs(
        [(args.output, text)], protected=inputs,
        publish=lambda staged, path: _publish_new_workflow_csv(staged, path, "Reconciliation file"),
    )
    print(conclusion)
    print(f"Reconciliation written to {args.output}.")


def _weekly_file(args: argparse.Namespace) -> None:
    output_format = args.output.suffix.casefold()
    if output_format not in (".csv", ".html"):
        raise ValueError(f"{args.output}: Choose a .csv or .html output file.")
    exports = None
    serial_reviews = {}
    if args.command == "weekly-exports":
        exports = reconcile_weekly_exports(
            args.wms, args.station, args.plan,
            frozen_samples=args.frozen_samples, include_failures=args.include_failures,
        )
        counts_path = args.plan
        inputs = (args.records, args.wms, args.station, args.plan)
        if args.frozen_samples is not None:
            inputs += (args.frozen_samples,)
            serial_reviews = review_weekly_serials(args.frozen_samples, exports)
    else:
        counts_path = args.counts
        inputs = (args.records, counts_path)
    conclusion, metadata, columns, rows = weekly_handoff(
        args.records, counts_path, args.alpha, receiving_details=args.receiving_details, exports=exports,
        review_samples=frozenset(serial_reviews), day_first=args.day_first,
    )
    unit_tables = None
    if exports is not None and exports.include_failures:
        tables = weekly_unit_tables(exports, serial_reviews)
        key_indices = (
            tuple(columns.index(name) for name in ("Receipt No", "Order Line", "Inspection Item"))
            if "Order Line" in columns else (0,)
        )
        unit_tables = [tables.get(tuple(str(row[index]) for index in key_indices), []) for row in rows]
    if output_format == ".csv":
        if unit_tables is not None and any(unit_tables):
            columns += ("Unit Details",)
            rows = [(*row, weekly_unit_cell(tables_for_row)) for row, tables_for_row in zip(rows, unit_tables)]
        text = "\ufeff" + _workflow_csv(columns, rows, lineterminator="\r\n")
    else:
        text = render_weekly_handoff(conclusion, metadata, columns, rows, unit_tables=unit_tables)
    _write_outputs(
        [(args.output, text)], protected=inputs,
        publish=lambda staged, path: _publish_new_workflow_csv(staged, path, "Weekly handoff file"),
    )
    print(conclusion)
    print(f"Weekly handoff written to {args.output}.")


def _compare_files(args: argparse.Namespace) -> None:
    primary_label = (
        "Primary" if args.primary_label is None else validate_plan_label(args.primary_label)
    )
    comparison_label = (
        "Comparison" if args.comparison_label is None else validate_plan_label(args.comparison_label)
    )
    hint = (
        "For proposed designs, use 'lotbound assess' with --tolerance-count. "
        "For an observation CSV, add the recorded 'exceptions' counts."
    )
    primary_plan = read_plan_file(args.primary, missing_exceptions_hint=hint)
    comparison_plan = read_plan_file(args.comparison, missing_exceptions_hint=hint)
    _check_comparison_files(primary_plan, comparison_plan, args.primary, args.comparison)
    tolerance = args.tolerance_count
    if tolerance is not None:
        validate_tolerance(tolerance, sum(item.population for item in primary_plan))
    primary = audit(primary_plan, args.alpha)
    comparison = audit(comparison_plan, args.alpha)
    if args.report:
        report = render_report(
            primary, comparison=comparison, tolerance=tolerance,
            primary_label=args.primary_label, comparison_label=args.comparison_label,
        )
        _write_outputs([(args.report, report)], protected=(args.primary, args.comparison))
    if args.json_output:
        print(json.dumps({
            "primary": {"plan_id": "A", "label": primary_label, **_summary_json(primary, tolerance)},
            "comparison": {"plan_id": "B", "label": comparison_label, **_summary_json(comparison, tolerance)},
        }))
    else:
        labeled = args.primary_label is not None or args.comparison_label is not None
        print(f"{'Plan A: ' if labeled else ''}{primary_label} sample allocation")
        _summary(primary, tolerance, details=args.details)
        print()
        print(f"{'Plan B: ' if labeled else ''}{comparison_label} sample allocation")
        next_step = f"Open {args.report}." if args.report else f"Review {args.primary} and {args.comparison}."
        _summary(comparison, tolerance, details=args.details, next_step=next_step)


def _verify_file(args: argparse.Namespace) -> None:
    if args.columns is not None and args.plan is None:
        raise ValueError("--columns requires --plan.")
    columns = _StrataColumns(args.columns or {})
    expected_alpha = _verification_alpha_file(args.alpha_file) if args.alpha_file else args.alpha
    tolerance = args.tolerance_count
    result, recorded_tolerance = read_audit_record(args.certificate)
    if recorded_tolerance is not None:
        if tolerance is not None and tolerance != recorded_tolerance:
            raise ValueError("Expected tolerance differs from the certificate's recorded tolerance.")
        tolerance = recorded_tolerance
    if expected_alpha is not None and result.alpha != expected_alpha:
        if args.alpha_file:
            raise ValueError(f"Certificate alpha differs from expected alpha in {args.alpha_file}.")
        raise ValueError(f"Certificate alpha {_risk_label(result.alpha)} "
                         f"differs from expected alpha {_risk_label(expected_alpha)}.")
    if args.plan:
        plan = read_plan_file(args.plan, observation_columns=columns)
        if set(result.strata) != set(plan):
            detail = _plan_difference(result.strata, plan, ("population", "sample"))
            raise ValueError(
                f"Certificate strata differ between {args.certificate} and {args.plan}. "
                f"{detail} Use the observation CSV that was used to make the certificate."
            )
    if tolerance is not None:
        validate_tolerance(tolerance, sum(item.population for item in result.strata))
    if args.json_output:
        input_columns = {"input_columns": columns.used} if columns.used else {}
        print(json.dumps({"certificate_valid": True, **_summary_json(result, tolerance), **input_columns}))
        return
    upper = result.upper.total
    if tolerance is None:
        print(f"Verified result: upper bound {upper:,}.")
    else:
        print(f"Verified result. {_audit_verdict(upper, tolerance)}")
        print(f"Upper bound: {upper:,} | Limit: {tolerance:,}")
    if args.plan:
        print(f"Inspection counts match {args.plan}.")
        _print_input_columns(columns.used)
    if args.details:
        print(f"Risk threshold (alpha): {_risk_label(result.alpha)}.")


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
        (args.output / "uneven.json", certificate_text(uneven, tolerance)),
        (args.output / "balanced.json", certificate_text(balanced, tolerance)),
    ])
    print("Uneven warehouse allocation")
    _summary(uneven, tolerance, details=args.details)
    print()
    print("Proportional warehouse allocation")
    _summary(balanced, tolerance, details=args.details, next_step=f"Open {args.output / 'report.html'}.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    if argv is None:
        configure_console_output()
    parser = argparse.ArgumentParser(
        prog="lotbound", description="Compute exact finite-lot bounds after zero findings."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("assess", help="Assess one or two sample designs before inspection.")
    plan.add_argument("design", type=Path)
    plan.add_argument("comparison", type=Path, nargs="?", help="second design for the same population")
    plan.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                      help="risk threshold as an exact decimal (default: 0.05)")
    plan.add_argument("--exact-risk", action="store_true",
                      help="include the full miss-probability fraction in text output")
    plan.set_defaults(handler=_assess_file)
    planner = commands.add_parser("plan", help="Find the smallest sample for a zero-finding inspection.")
    planner.add_argument("populations", type=Path, help="CSV with stratum and population columns, or a frame CSV")
    planner.add_argument("--from-frame", action="store_true",
                         help="count units by stratum from a frame with lot_id, stratum and unit_id")
    planner.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                         help="risk threshold as an exact decimal (default: 0.05)")
    planner.add_argument("--tolerance-count", action=_StoreOnce, type=_tolerance_count, required=True,
                         help="maximum acceptable number of exceptions in the lot")
    planner.add_argument("--design-out", type=Path, help="write a design CSV for assess or audit --design")
    planner.set_defaults(handler=_plan_sample_file)
    draw = commands.add_parser("draw", help="Draw a stratified checklist from a complete lot CSV.")
    draw.add_argument("frame", type=Path, help="full lot CSV with lot_id, stratum and unit_id")
    draw.add_argument("design", type=Path, help="design CSV from plan --design-out")
    draw.add_argument("--seed", type=int, required=True, help="integer seed for a repeatable draw")
    draw.add_argument("--output", type=Path, required=True, help="write the sampled units to a new CSV")
    draw.add_argument("--keep-column", action="append", default=[], metavar="HEADER",
                      help="copy a named frame column into the checklist (repeatable)")
    draw.add_argument("--details", action="store_true", help="show the seed, generator and per-stratum counts")
    draw.set_defaults(handler=_draw_file)
    for command in (planner, draw):
        command.add_argument("--frame-columns", action=_StoreOnce, type=partial(_column_mapping, fields=UNIT_COLUMNS),
                             metavar="FIELD=HEADER,...", help="map missing lot_id, stratum or unit_id frame headers")
    tally = commands.add_parser("tally", help="Match inspection results to a checklist and summarize them.")
    tally.add_argument("checklist", type=Path, help="checklist CSV from draw")
    tally.add_argument("results", type=Path, help="results CSV with unit_id, result and optional lot_id")
    tally.add_argument("--design", type=Path, required=True, help="same design CSV used with draw")
    tally.add_argument("--output", type=Path, required=True, help="write a new observations or exceptions CSV")
    tally.add_argument("--details", action="store_true", help="show per-stratum counts")
    tally.add_argument("--include-lot-id", action="store_true", help="include the checklist lot ID in observations")
    tally.add_argument(
        "--result-columns", action=_StoreOnce, type=partial(_column_mapping, fields=(*RESULT_COLUMNS, "lot_id")),
        metavar="FIELD=HEADER,...", help="map missing unit_id, result or lot_id headers in the results CSV",
    )
    tally.add_argument("--pass-fail", action="store_true", help="also read PASS and FAIL as ok and exception")
    tally.add_argument("--exceptions-only", action="store_true",
                       help="write one row per failed unit instead of observations")
    tally.add_argument("--keep-column", action="append", default=[], metavar="HEADER",
                       help="copy a named checklist column with --exceptions-only (repeatable)")
    tally.set_defaults(handler=_tally_file)
    run = commands.add_parser("audit", help="Review inspection observations and compute a bound after zero findings.")
    run.add_argument("plan", metavar="observations", type=Path,
                     help=f"inspection CSV with {','.join(OBSERVATION_COLUMNS)}")
    run.add_argument("--design", type=Path, help="check the observations against this preset design CSV")
    run.add_argument("--design-columns", action=_StoreOnce,
                     type=partial(_column_mapping, fields=("stratum", "population", "sample")),
                     metavar="FIELD=HEADER,...", help="map missing headers in the preset design CSV")
    run.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                     help="risk threshold as an exact decimal (default: 0.05)")
    run.add_argument("--certificate", type=Path, help="write a JSON certificate with any preset tolerance")
    run.add_argument("--report", type=Path, help="write a self-contained HTML report")
    run.add_argument("--output-dir", type=Path,
                     help="publish the JSON certificate and HTML report in a new directory")
    run.set_defaults(handler=_audit_file)
    archive = commands.add_parser("archive", help="Save a zero-finding audit with its receiving record.")
    archive.add_argument("checklist", type=Path, help="checklist CSV from draw")
    archive.add_argument("results", type=Path, help="results CSV with unit_id, result and optional lot_id")
    archive.add_argument("--design", type=Path, required=True, help="same design CSV used with draw")
    archive.add_argument("--inspection-record", type=Path, required=True, help="one-row receiving record CSV")
    archive.add_argument("--seed", action=_StoreOnce, type=int, required=True, help="seed recorded at the draw")
    archive.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                         help="risk threshold as an exact decimal (default: 0.05)")
    archive.add_argument("--tolerance-count", action=_StoreOnce, type=_tolerance_count, required=True,
                         help="preset maximum acceptable number of exceptions in the lot")
    archive.add_argument("--output-dir", type=Path, required=True,
                         help="write summary.csv, report.html and certificate.json to a new directory")
    archive.set_defaults(handler=_archive_file)
    reconcile = commands.add_parser("reconcile", help="Match WMS, station and preset pallet sample exports.")
    reconcile.add_argument("wms", type=Path, help="WMS CSV with pallet quantities")
    reconcile.add_argument("station", type=Path, help="station CSV with one PASS or FAIL result per inspected serial")
    reconcile.add_argument("plan", type=Path, help="preset pallet sample CSV")
    reconcile.add_argument("--output", type=Path, required=True, help="write one .csv or .html reconciliation file")
    reconcile.set_defaults(handler=_reconcile_file, serials=False)
    serials = commands.add_parser("reconcile-serials", help="Check station serials against a frozen sample list.")
    serials.add_argument("sample_list", type=Path, help="frozen CSV with one selected serial per row")
    serials.add_argument("station", type=Path, help="station CSV with one PASS or FAIL result per inspected serial")
    serials.add_argument("--output", type=Path, required=True, help="write one .csv or .html reconciliation file")
    serials.set_defaults(handler=_reconcile_file, serials=True)
    weekly = commands.add_parser("weekly", help="Summarize reconciled receipts for weekly handoff.")
    weekly.add_argument("records", type=Path, help="CSV with inspection details and preset limits")
    weekly.add_argument("counts", type=Path, help="CSV with reconciled pallet counts")
    weekly.add_argument("--receiving-details", action="store_true", help="include lot size and inspection date")
    weekly.add_argument("--day-first", action="store_true", help="read D/M/YYYY dates in the inspection records")
    weekly_exports = commands.add_parser("weekly-exports", help="Hand off receiving exports at the weekly cutoff.")
    weekly_exports.add_argument("records", type=Path, help="CSV with inspection details and preset limits")
    weekly_exports.add_argument("wms", type=Path, help="WMS CSV with pallet quantities")
    weekly_exports.add_argument("station", type=Path, help="station CSV with one result per inspected serial")
    weekly_exports.add_argument("plan", type=Path, help="preset pallet sample CSV")
    weekly_exports.add_argument("--frozen-samples", action=_StoreOnce, type=Path,
                                help="compare the frozen serial CSV and include unit details in the handoff")
    weekly_exports.add_argument("--include-failures", action="store_true",
                                help="include failed serials and their station measurements")
    weekly_exports.set_defaults(receiving_details=False, day_first=False)
    for command in (weekly, weekly_exports):
        command.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                             help="shared preset risk threshold as an exact decimal (default: 0.05)")
        command.add_argument("--output", type=Path, required=True, help="write one .csv or .html handoff file")
        command.set_defaults(handler=_weekly_file)
    compare = commands.add_parser("compare", help="Compare two zero-exception plans.")
    compare.add_argument("primary", type=Path)
    compare.add_argument("comparison", type=Path)
    compare.add_argument("--alpha", action=_StoreOnce, type=_decimal_alpha, default=DEFAULT_ALPHA,
                         help="shared risk threshold as an exact decimal (default: 0.05)")
    compare.add_argument("--report", type=Path, help="write a self-contained comparison report")
    compare.add_argument("--primary-label", help="display label for the first plan")
    compare.add_argument("--comparison-label", help="display label for the second plan")
    compare.set_defaults(handler=_compare_files)
    check = commands.add_parser("verify", help="Validate an exact JSON certificate.")
    check.add_argument("certificate", type=Path)
    check.add_argument("--plan", type=Path, help="verify that the certificate matches this CSV")
    for command in (run, check):
        command.add_argument("--columns", action=_StoreOnce, type=_column_mapping, metavar="FIELD=HEADER,...",
                             help="map missing observation fields to CSV headers")
    alpha_source = check.add_mutually_exclusive_group()
    alpha_source.add_argument("--alpha", action=_StoreOnce, type=_verification_alpha,
                              help="expected exact risk threshold, as a decimal or fraction")
    alpha_source.add_argument("--alpha-file", type=Path,
                              help="UTF-8 file with one expected exact risk threshold")
    check.set_defaults(handler=_verify_file)
    for command in (plan, run, compare, check):
        command.add_argument("--json", action="store_true", dest="json_output",
                             help="write a machine-readable summary to stdout")
        command.add_argument("--tolerance-count", action=_StoreOnce, type=_tolerance_count,
                             required=command is plan,
                             help="preset maximum acceptable number of exceptions in the lot")
    sample = commands.add_parser("demo", help="Reproduce the bundled warehouse example.")
    sample.add_argument("--output", type=Path, default=Path("build"), help="output directory")
    sample.set_defaults(handler=_demo)
    for command in (plan, planner, run, archive, compare, check, sample):
        command.add_argument("--details", action="store_true", help="show risk calculation details")
    args = parser.parse_args(argv)
    try:
        return args.handler(args) or 0
    except (OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: error: {error}\n")
