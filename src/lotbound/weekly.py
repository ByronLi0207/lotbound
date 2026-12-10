"""Summarize previously reconciled receiving inspections for handoff."""

from collections import defaultdict
from fractions import Fraction
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional

from .core import Stratum, _StrataValidationError, _validated_strata, audit, validate_tolerance
from .display import nominal_percent
from .exchange import CsvRow, _CSV_COUNT, read_unit_rows
from .inspection import OBSERVATION_COLUMNS, _RECEIPT_FIELDS, inspection_date


_LIMIT = "exception limit (ea)"
_RECEIPT = "receipt no"
_FOLLOW = "Follow inspection procedure"
_INSUFFICIENT = "Insufficient evidence for the exception limit"
_PENDING = "Inspection pending"
_SUPPORTS = "Supports the exception limit"
_COLUMNS = (
    "Receipt No", "Part No", "Inspection Item", "Decision", "Inspected",
    "Exceptions", "Exception Limit",
)
_ReceiptSummary = tuple[str, str, str, str, int, int, int, Optional[int]]


def _count(row: CsvRow, column: str) -> int:
    value = row[column]
    location = row.location(column)
    if _CSV_COUNT.fullmatch(value) is None:
        raise ValueError(
            f'{location}: Use digits without commas or quote a grouped count like "1,250". '
            "Use a point for decimals."
        )
    whole, _, decimal = value.replace(",", "").partition(".")
    count = int(whole)
    if count < 0 or decimal.rstrip("0"):
        raise ValueError(f"{location}: Enter the recorded whole count of zero or more.")
    return count


def _summarize_receipt(
    record: CsvRow, details: list[CsvRow], counts_path: Path, alpha: Fraction,
) -> _ReceiptSummary:
    if not details:
        raise ValueError(
            f"{record.location(_RECEIPT)}: No counts for receipt {record[_RECEIPT]!r} in {counts_path}. "
            "Add the reconciled rows for this receipt."
        )
    inspected = findings = 0
    strata = []
    for row in details:
        population, sample, exceptions = (_count(row, field) for field in OBSERVATION_COLUMNS[1:])
        if exceptions > sample:
            raise ValueError(
                f"{row.location('exceptions')}: Exception count cannot exceed the inspected count. "
                "Check the tally for this pallet."
            )
        strata.append(Stratum(row["stratum"], population, sample))
        inspected += sample
        findings += exceptions
    try:
        _validated_strata(strata, locate_errors=True)
    except _StrataValidationError as error:
        assert error.index is not None  # Missing detail was checked above.
        location = details[error.index].location(error.field)
        raise ValueError(f"{location}: {error}. Correct the reconciled counts for this receipt.") from None
    limit = _count(record, _LIMIT)
    try:
        validate_tolerance(limit, sum(stratum.population for stratum in strata))
    except ValueError as error:
        raise ValueError(f"{record.location(_LIMIT)}: {error} Check the preset exception limit.") from None

    upper = None
    if findings:
        decision = _FOLLOW
    elif not inspected:
        decision = _PENDING
    else:
        upper = audit(strata, alpha).upper.total
        decision = _SUPPORTS if upper <= limit else _INSUFFICIENT
    return record[_RECEIPT], record["part no"], record["inspection item"], decision, inspected, findings, limit, upper


def weekly_handoff(
    records_path: Path, counts_path: Path, alpha: Fraction,
) -> tuple[str, list[tuple[str, str]], tuple[str, ...], list[tuple[object, ...]]]:
    """Join weekly inputs by receipt and order the handoff by decision."""
    records: dict[str, CsvRow] = {}
    dates = []
    measurements = set()
    for row in read_unit_rows(
        records_path, (*_RECEIPT_FIELDS, _LIMIT), collapse_header_spaces=True, skip_blank_rows=True,
        aliases={"grn": _RECEIPT, "sku": "part no", "exception limit (units)": _LIMIT},
    ):
        receipt = row[_RECEIPT]
        if receipt in records:
            raise ValueError(
                f"{row.location(_RECEIPT)}: Duplicate receipt {receipt!r} (first on line {records[receipt].line}). "
                "Keep one inspection record per receipt."
            )
        for field in (_RECEIPT, "part no", "inspection item", "measurement unit"):
            if not row[field].isprintable():
                raise ValueError(f"{row.location(field)}: Enter a value using printable characters.")
        dates.append(inspection_date(row))
        measurements.add(row["measurement unit"])
        records[receipt] = row
    if not records:
        raise ValueError(f"{records_path}: Add at least one inspection record below the CSV header.")

    details: dict[str, list[CsvRow]] = defaultdict(list)
    for row in read_unit_rows(
        counts_path, (_RECEIPT, *OBSERVATION_COLUMNS), collapse_header_spaces=True, skip_blank_rows=True,
        aliases={"grn": _RECEIPT, "lot_id": _RECEIPT, "lpn": "stratum", "pallet id": "stratum"},
    ):
        receipt = row[_RECEIPT]
        if receipt not in records:
            raise ValueError(
                f"{row.location(_RECEIPT)}: No inspection record for receipt {receipt!r} in {records_path}. "
                "Add the matching inspection record or remove counts for receipts outside this run."
            )
        details[receipt].append(row)

    groups: dict[str, list[_ReceiptSummary]] = {label: [] for label in (_FOLLOW, _INSUFFICIENT, _PENDING, _SUPPORTS)}
    for receipt, record in records.items():
        summary = _summarize_receipt(record, details[receipt], counts_path, alpha)
        groups[summary[3]].append(summary)
    follow_up = len(records) - len(groups[_SUPPORTS])
    verb = "needs" if follow_up == 1 else "need"
    receipt_label = "receipt" if len(records) == 1 else "receipts"
    conclusion = f"{follow_up:,} of {len(records):,} {receipt_label} {verb} follow-up."
    try:
        installed_version = version("lotbound")
    except PackageNotFoundError:
        installed_version = "Uninstalled source"
    first, last = min(dates), max(dates)
    metadata = [
        ("LotBound version", installed_version),
        ("Inspection records", records_path.name),
        ("Reconciled counts", counts_path.name),
        ("Inspection dates", first if first == last else f"{first} to {last}"),
        ("Measurement units", ", ".join(sorted(measurements))),
        ("Count unit", "ea"),
        ("Nominal confidence", nominal_percent(1 - alpha)),
    ]
    rows = [row for group in groups.values() for row in group]
    if any(row[-1] is not None for row in rows):
        return conclusion, metadata, (*_COLUMNS, "Upper Bound"), rows
    return conclusion, metadata, _COLUMNS, [row[:-1] for row in rows]
