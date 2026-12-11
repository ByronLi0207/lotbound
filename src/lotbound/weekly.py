"""Summarize previously reconciled receiving inspections for handoff."""

from collections import defaultdict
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
_PENDING = "Inspection pending"
_SUPPORTS = "Supports the exception limit"
_COLUMNS = (
    "Receipt No", "Part No", "Inspection Item", "Decision", "Inspected",
    "Exceptions", "Exception Limit (ea)", "Upper Bound (ea)",
)
_ReceiptSummary = tuple[str, str, str, str, int, int, int, Optional[int]]
_InspectionKey = tuple[str, ...]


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
) -> tuple[_ReceiptSummary, int]:
    if not details:
        raise ValueError(
            f"{record.location(_RECEIPT)}: No counts for {_key_label(key)} in {counts_path}. "
            "Add the reconciled rows for this receipt."
        )
    inspected = findings = 0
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
    if findings:
        decision = _FOLLOW
    elif not inspected:
        decision = _PENDING
    else:
        upper = audit(strata, alpha).upper.total
        decision = _SUPPORTS if upper <= limit else _INSUFFICIENT
    summary = (record[_RECEIPT], record["part no"], record[_ITEM], decision, inspected, findings, limit, upper)
    return summary, lot_size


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
) -> tuple[str, list[tuple[str, str]], tuple[str, ...], list[tuple[object, ...]]]:
    """Join weekly inputs on their inspection keys and order the handoff by decision."""
    records: dict[_InspectionKey, CsvRow] = {}
    dates: dict[_InspectionKey, str] = {}
    composite = False
    for row in read_unit_rows(
        records_path, (*_RECEIPT_FIELDS, _LIMIT), optional=(_LINE,),
        collapse_header_spaces=True, skip_blank_rows=True,
        aliases={"grn": _RECEIPT, "sku": "part no", "exception limit (units)": _LIMIT},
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
        dates[key] = inspection_date(row)
        records[key] = row
    if not records:
        raise ValueError(f"{records_path}: Add at least one inspection record below the CSV header.")

    details: dict[_InspectionKey, list[CsvRow]] = defaultdict(list)
    count_headers: dict[str, CsvLocation] = {}

    def check_count_headers() -> None:
        if composite and _LINE not in count_headers:
            raise ValueError(f"{count_headers[_RECEIPT]}: Add an {_LINE.title()} column to match {records_path}.")
        if not composite and _LINE in count_headers:
            raise ValueError(f"{count_headers[_LINE]}: Add an {_LINE.title()} column to {records_path}.")
        if composite and _ITEM not in count_headers:
            raise ValueError(f"{count_headers[_LINE]}: Add an {_ITEM.title()} column to match {records_path}.")

    for row in read_unit_rows(
        counts_path, (_RECEIPT, *OBSERVATION_COLUMNS),
        optional=(_LINE, _ITEM, "sku", "supplier lot", _RECONCILIATION, _PLANNED),
        allow_blank=(_LINE, _ITEM, "sku", "supplier lot", _PLANNED),
        collapse_header_spaces=True, skip_blank_rows=True, header_locations=count_headers,
        aliases={
            "grn": _RECEIPT, "lot_id": _RECEIPT, "lpn": "stratum", "pallet id": "stratum",
            "lot size (ea)": "population", "inspected (ea)": "sample", "exceptions (ea)": "exceptions",
        },
    ):
        if not details:
            check_count_headers()
        status = row.values.get(_RECONCILIATION)
        if status is not None:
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

    receiving_details = receiving_details or composite or _RECONCILIATION in count_headers
    has_supplier = receiving_details and any(row.values.get("supplier lot") for rows in details.values() for row in rows)
    columns = _COLUMNS
    if receiving_details:
        columns = (
            "Receipt No", *(("Order Line",) if composite else ()), "Part No", "Inspection Item",
            *(("Supplier Lot",) if has_supplier else ()), "Inspection Date", "Decision", "Inspected (ea)",
            "Lot Size (ea)", "Exceptions (ea)", "Exception Limit (ea)", "Upper Bound (ea)",
        )
    groups: dict[str, list[tuple[object, ...]]] = {label: [] for label in (_FOLLOW, _INSUFFICIENT, _PENDING, _SUPPORTS)}
    for key, record in records.items():
        pallets = details[key]
        summary, lot_size = _summarize_receipt(key, record, pallets, counts_path, alpha)
        receipt, part, item, decision, inspected, findings, limit, upper = summary
        result_row: tuple[object, ...] = summary
        if receiving_details:
            identifiers: tuple[str, ...] = (receipt, record[_LINE], part, item) if composite else (receipt, part, item)
            if has_supplier:
                lots = dict.fromkeys(row["supplier lot"] for row in pallets if row.values.get("supplier lot"))
                identifiers += ("; ".join(lots),)
            result_row = (*identifiers, dates[key], decision, inspected, lot_size, findings, limit, upper)
        groups[decision].append(result_row)
    follow_up = len(records) - len(groups[_SUPPORTS])
    verb = "needs" if follow_up == 1 else "need"
    kind = "inspection" if composite else "receipt"
    plural = "s" if len(records) != 1 else ""
    conclusion = f"{follow_up:,} of {len(records):,} {kind}{plural} {verb} follow-up."
    try:
        installed_version = version("lotbound")
    except PackageNotFoundError:
        installed_version = "Uninstalled source"
    first, last = min(dates.values()), max(dates.values())
    metadata = [
        ("LotBound version", installed_version),
        ("Inspection records", records_path.name),
        ("Reconciled counts", counts_path.name),
        ("Inspection dates", first if first == last else f"{first} to {last}"),
        ("Count unit", "ea"),
        ("Nominal confidence", nominal_percent(1 - alpha)),
    ]
    rows = [row for group in groups.values() for row in group]
    if receiving_details and all(row[-1] is None for row in rows):
        columns = columns[:-1]
        rows = [row[:-1] for row in rows]
    return conclusion, metadata, columns, rows
