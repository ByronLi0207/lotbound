"""Summarize previously reconciled receiving inspections for handoff."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional

from .core import Stratum, _StrataValidationError, _validated_strata, audit, validate_tolerance
from .display import nominal_percent
from .exchange import CsvLocation, CsvRow, _CSV_COUNT, read_unit_rows
from .inspection import OBSERVATION_COLUMNS, _RECEIPT_FIELDS, inspection_date


_LIMIT = "exception limit (ea)"
_RECEIPT = "receipt no"
_LINE = "order line"
_ITEM = "inspection item"
_RECONCILIATION = "reconciliation"
_PLANNED = "planned sample (ea)"
_FOLLOW = "Follow inspection procedure"
_INSUFFICIENT = "Insufficient evidence for the exception limit"
_IN_PROGRESS = "Inspection in progress"
_PENDING = "Inspection pending"
_SUPPORTS = "Supports the exception limit"
_REVIEW = "Review frozen sample"
_COLUMNS = (
    "Receipt No", "Part No", "Inspection Item", "Decision", "Inspected",
    "Exceptions", "Exception Limit (ea)", "Upper Bound (ea)",
)
_ReceiptSummary = tuple[str, str, str, str, int, int, int, Optional[int]]
_InspectionKey = tuple[str, ...]
_UnitTable = tuple[str, tuple[str, ...], list[tuple[object, ...]]]


@dataclass(frozen=True)
class _WeeklyExports:
    rows: list[CsvRow]
    headers: dict[str, CsvLocation]
    wms: Path
    station: Path
    plan: Path
    station_rows: list[CsvRow]
    station_fields: dict[str, str]
    frozen_samples: Optional[Path]
    include_failures: bool


def weekly_unit_tables(
    exports: _WeeklyExports, serial_reviews: dict[_InspectionKey, list[tuple[object, ...]]],
) -> dict[_InspectionKey, list[_UnitTable]]:
    """Keep out-of-sample, uninspected and failed units with their inspection."""
    tables: dict[_InspectionKey, list[_UnitTable]] = defaultdict(list)
    for key, rows in serial_reviews.items():
        tables[key].append(("Serial differences", ("LPN", "Serial Number", "Status", "Source"), rows))
    failures: dict[_InspectionKey, list[CsvRow]] = defaultdict(list)
    for row in exports.station_rows:
        if row["result"].casefold() == "fail":
            key = (row["grn"], *(row[name] for name in (_LINE, _ITEM) if name in row.values))
            failures[key].append(row)
    for key, rows in failures.items():
        fields = [name for name in exports.station_fields if any(name in row.values for row in rows)]
        names = ("LPN", "Serial Number", *(exports.station_fields[name] for name in fields), "Station Line")
        values = [
            (row["lpn"], row["serial number"], *(row.values.get(name) for name in fields), row.line)
            for row in rows
        ]
        tables[key].append(("Failed units", names, values))
    return tables


def weekly_unit_cell(tables: list[_UnitTable]) -> str:
    """Put the detail rows in one CSV cell to keep one main row per inspection."""
    lines = []
    for title, columns, rows in tables:
        if title == "Serial differences":
            for lpn, serial, status, source in rows:
                parts = [str(status), f"LPN {lpn}"]
                if serial is not None:
                    parts.append(f"Serial Number {serial}")
                lines.append(" | ".join((*parts, str(source))))
        else:
            for lpn, serial, *values, line in rows:
                measurements = (f"{name}: {value}" for name, value in zip(columns[2:-1], values) if value is not None)
                lines.append(" | ".join(("FAIL", f"LPN {lpn}", f"Serial Number {serial}", *measurements,
                                         f"Station line {line}")))
    return "\n".join(lines)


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
    key: _InspectionKey, record: CsvRow, details: list[CsvRow], counts_path: Path, alpha: Fraction,
    *, using_exports: bool, review_sample: bool = False,
) -> tuple[_ReceiptSummary, int, int]:
    if not details:
        fix = (
            "Add the matching WMS and preset pallet rows for this inspection."
            if using_exports else "Add the reconciled rows for this receipt."
        )
        raise ValueError(
            f"{record.location(_RECEIPT)}: No counts for {_key_label(key)} in {counts_path}. {fix}"
        )
    inspected = findings = planned = 0
    strata = []
    pending = None
    for row in details:
        population, sample, exceptions = (_count(row, field) for field in OBSERVATION_COLUMNS[1:])
        if exceptions > sample:
            raise ValueError(
                f"{row.location('exceptions')}: Exception count cannot exceed the inspected count. "
                "Check the tally for this pallet."
            )
        status = row.values.get(_RECONCILIATION, "").casefold()
        if status == "pending":
            if sample:
                raise ValueError(
                    f"{row.location('sample')}: A pending pallet has inspections. Reconcile the source exports again."
                )
            pending = row
        if status == "matched" and _PLANNED in row.values and sample != _count(row, _PLANNED):
            raise ValueError(
                f"{row.location('sample')}: Inspected count differs from the preset sample. "
                "Reconcile the source exports again."
            )
        if using_exports:
            planned += _count(row, _PLANNED)
        strata.append(Stratum(row["stratum"], population, sample))
        inspected += sample
        findings += exceptions
    if pending is not None and inspected:
        raise ValueError(
            f"{pending.location(_RECONCILIATION)}: Other pallets in this inspection have results. "
            "Complete the pending pallet and reconcile the source exports again."
        )
    try:
        _validated_strata(strata, locate_errors=True)
    except _StrataValidationError as error:
        assert error.index is not None  # Missing detail was checked above.
        location = details[error.index].location(error.field)
        raise ValueError(f"{location}: {error}. Correct the reconciled counts for this receipt.") from None
    limit = _count(record, _LIMIT)
    lot_size = sum(stratum.population for stratum in strata)
    try:
        validate_tolerance(limit, lot_size)
    except ValueError as error:
        raise ValueError(f"{record.location(_LIMIT)}: {error} Check the preset exception limit.") from None

    upper = None
    if review_sample:
        decision = _REVIEW
        if findings:
            decision += f" ({_FOLLOW.lower()})"
        elif not inspected:
            decision += f" ({_PENDING.lower()})"
        elif inspected < planned:
            decision += f" ({_IN_PROGRESS.lower()})"
    elif findings:
        decision = _FOLLOW
    elif using_exports and 0 < inspected < planned:
        decision = _IN_PROGRESS
    elif not inspected:
        decision = _PENDING
    else:
        upper = audit(strata, alpha).upper.total
        decision = _SUPPORTS if upper <= limit else _INSUFFICIENT
    summary = (record[_RECEIPT], record["part no"], record[_ITEM], decision, inspected, findings, limit, upper)
    return summary, lot_size, planned


def _key_label(key: _InspectionKey) -> str:
    if len(key) == 1:
        return f"receipt {key[0]!r}"
    return f"receipt {key[0]!r}, order line {key[1]!r}, inspection item {key[2]!r}"


def _inspection_key(row: CsvRow) -> _InspectionKey:
    if _LINE not in row.values:
        return (row[_RECEIPT],)
    for field in (_LINE, _ITEM):
        if not row[field] or not row[field].isprintable():
            raise ValueError(f"{row.location(field)}: Enter a value using printable characters.")
    return row[_RECEIPT], row[_LINE], row[_ITEM]


def weekly_handoff(
    records_path: Path, counts_path: Path, alpha: Fraction, *, receiving_details: bool = False,
    exports: Optional[_WeeklyExports] = None,
    review_samples: frozenset[_InspectionKey] = frozenset(),
    day_first: bool = False,
) -> tuple[str, list[tuple[str, str]], tuple[str, ...], list[tuple[object, ...]]]:
    """Join weekly inputs on their inspection keys and order the handoff by decision."""
    records: dict[_InspectionKey, CsvRow] = {}
    dates: dict[_InspectionKey, str] = {}
    composite = False
    for row in read_unit_rows(
        records_path, (*_RECEIPT_FIELDS, _LIMIT), optional=(_LINE,),
        collapse_header_spaces=True, skip_blank_rows=True,
        aliases={
            "grn": _RECEIPT, "receipt number": _RECEIPT, "sku": "part no", "item number": "part no",
            "exception limit (units)": _LIMIT,
        },
    ):
        composite = _LINE in row.values
        key = _inspection_key(row)
        if key in records:
            scope = "receipt, order line, and inspection item" if composite else "receipt"
            label = _key_label(key)
            raise ValueError(
                f"{row.location(_RECEIPT)}: Duplicate {label} (first on line {records[key].line}). "
                f"Keep one inspection record per {scope}."
            )
        for field in (_RECEIPT, "part no", _ITEM, "measurement unit"):
            if not row[field].isprintable():
                raise ValueError(f"{row.location(field)}: Enter a value using printable characters.")
        dates[key] = inspection_date(row, day_first=day_first)
        records[key] = row
    if not records:
        raise ValueError(f"{records_path}: Add at least one inspection record below the CSV header.")

    details: dict[_InspectionKey, list[CsvRow]] = defaultdict(list)
    count_headers = exports.headers if exports is not None else {}

    def check_count_headers() -> None:
        if composite and _LINE not in count_headers:
            raise ValueError(f"{count_headers[_RECEIPT]}: Add an {_LINE.title()} column to match {records_path}.")
        if not composite and _LINE in count_headers:
            raise ValueError(f"{count_headers[_LINE]}: Add an {_LINE.title()} column to {records_path}.")
        if composite and _ITEM not in count_headers:
            raise ValueError(f"{count_headers[_LINE]}: Add an {_ITEM.title()} column to match {records_path}.")

    count_rows = exports.rows if exports is not None else read_unit_rows(
        counts_path, (_RECEIPT, *OBSERVATION_COLUMNS),
        optional=(_LINE, _ITEM, "sku", "supplier lot", _RECONCILIATION, _PLANNED),
        allow_blank=(_LINE, _ITEM, "sku", "supplier lot", _PLANNED),
        collapse_header_spaces=True, skip_blank_rows=True, header_locations=count_headers,
        aliases={
            "grn": _RECEIPT, "lot_id": _RECEIPT, "lpn": "stratum", "pallet id": "stratum",
            "lot size (ea)": "population", "inspected (ea)": "sample", "exceptions (ea)": "exceptions",
        },
    )
    for row in count_rows:
        if not details:
            check_count_headers()
        status = row.values.get(_RECONCILIATION)
        if status is not None and exports is None:
            if status.casefold() not in ("matched", "pending"):
                raise ValueError(
                    f"{row.location(_RECONCILIATION)}: {row[_RECONCILIATION]} "
                    "Correct the source exports and reconcile again before writing the handoff."
                )
        key = _inspection_key(row)
        if key not in records:
            raise ValueError(
                f"{row.location(_RECEIPT)}: No inspection record for {_key_label(key)} in {records_path}. "
                "Add the matching inspection record or remove counts for receipts outside this run."
            )
        record = records[key]
        if status is not None and "sku" in row.values and row["sku"] != record["part no"]:
            raise ValueError(
                f"{row.location('sku')}: SKU {row['sku']!r} differs from {record['part no']!r} "
                f"in {record.location('part no')}. Check the WMS export and inspection record."
            )
        details[key].append(row)
    if not details:
        check_count_headers()

    receiving_details = receiving_details or composite or exports is not None or _RECONCILIATION in count_headers
    has_supplier = receiving_details and any(row.values.get("supplier lot") for rows in details.values() for row in rows)
    columns = _COLUMNS
    if receiving_details:
        columns = (
            "Receipt No", *(("Order Line",) if composite else ()), "Part No", "Inspection Item",
            *(("Pallet IDs",) if exports is not None else ()),
            *(("Supplier Lot",) if has_supplier else ()), "Inspection Date", "Decision", "Inspected (ea)",
            *(("Planned Sample (ea)",) if exports is not None else ()),
            "Lot Size (ea)", "Exceptions (ea)", "Exception Limit (ea)", "Upper Bound (ea)",
        )
    groups: dict[str, list[tuple[object, ...]]] = {
        label: [] for label in (_FOLLOW, _REVIEW, _IN_PROGRESS, _INSUFFICIENT, _PENDING, _SUPPORTS)
    }
    in_progress = 0
    for key, record in records.items():
        pallets = details[key]
        summary, lot_size, planned = _summarize_receipt(
            key, record, pallets, counts_path, alpha, using_exports=exports is not None,
            review_sample=key in review_samples,
        )
        receipt, part, item, decision, inspected, findings, limit, upper = summary
        result_row: tuple[object, ...] = summary
        if receiving_details:
            identifiers: tuple[str, ...] = (receipt, record[_LINE], part, item) if composite else (receipt, part, item)
            if exports is not None:
                identifiers += ("; ".join(row["stratum"] for row in pallets),)
            if has_supplier:
                lots = dict.fromkeys(row["supplier lot"] for row in pallets if row.values.get("supplier lot"))
                identifiers += ("; ".join(lots),)
            progress = (planned,) if exports is not None else ()
            result_row = (*identifiers, dates[key], decision, inspected, *progress, lot_size, findings, limit, upper)
        groups[_REVIEW if key in review_samples else decision].append(result_row)
        in_progress += decision == _IN_PROGRESS or decision == f"{_REVIEW} ({_IN_PROGRESS.lower()})"
    follow_up = len(records) - len(groups[_SUPPORTS])
    verb = "needs" if follow_up == 1 else "need"
    kind = "inspection" if composite else "receipt"
    plural = "s" if len(records) != 1 else ""
    conclusion = f"{follow_up:,} of {len(records):,} {kind}{plural} {verb} follow-up."
    if in_progress:
        conclusion += f" {in_progress:,} in progress."
    if review_samples:
        review_verb = "needs" if len(review_samples) == 1 else "need"
        conclusion += f" {len(review_samples):,} {review_verb} frozen sample review."
    try:
        installed_version = version("lotbound")
    except PackageNotFoundError:
        installed_version = "Uninstalled source"
    first, last = min(dates.values()), max(dates.values())
    sources = [("Reconciled counts", counts_path.name)]
    if exports is not None:
        sources = [
            ("WMS export", exports.wms.name), ("Station results", exports.station.name),
            ("Preset samples", exports.plan.name),
        ]
        if exports.frozen_samples is not None:
            sources.append(("Frozen sample list", exports.frozen_samples.name))
    metadata = [
        ("LotBound version", installed_version),
        ("Inspection records", records_path.name),
        *sources,
        ("Inspection dates", first if first == last else f"{first} to {last}"),
        ("Count unit", "ea"),
        ("Nominal confidence", nominal_percent(1 - alpha)),
    ]
    include_unit_details = exports is not None and exports.include_failures
    if include_unit_details:
        metadata.append(("Risk threshold (alpha)", nominal_percent(alpha)))
    rows = [row for group in groups.values() for row in group]
    if receiving_details and not include_unit_details and all(row[-1] is None for row in rows):
        columns = columns[:-1]
        rows = [row[:-1] for row in rows]
    return conclusion, metadata, columns, rows
