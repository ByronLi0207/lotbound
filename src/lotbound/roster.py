"""Compare frozen receiving samples with station results by serial."""

from collections import Counter, defaultdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .exchange import CsvLocation, CsvRow
from .inspection import inspection_date
from .reconcile import _COMPOSITE, _KEY, _inspection_key, _pallet_key, _read_export, _require_composite
from .weekly import _WeeklyExports, _count


def _serial_keys(
    rows: list[CsvRow], fields: tuple[str, ...], *, station: bool,
) -> dict[tuple[str, ...], dict[tuple[str, ...], CsvRow]]:
    inspections: dict[tuple[str, ...], dict[tuple[str, ...], CsvRow]] = defaultdict(dict)
    seen: dict[tuple[str, ...], CsvLocation] = {}
    for row in rows:
        pallet = _pallet_key(row, fields)
        serial, = _pallet_key(row, ("serial number",))
        inspection = _inspection_key(pallet)
        key = (*inspection, serial)
        location = row.location("serial number")
        if key in seen:
            raise ValueError(
                f"{location}: Duplicate serial {serial!r} (first on line {seen[key].line}). "
                "Keep one row per serial and inspection."
            )
        seen[key] = location
        if station:
            if row["result"].casefold() not in ("pass", "fail"):
                raise ValueError(f"{row.location('result')}: Enter PASS or FAIL as recorded by the station.")
            if "inspection date" in row.values:
                inspection_date(row)
        inspections[inspection][(*pallet, serial)] = row
    return inspections


def _serial_statuses(
    selected: dict[tuple[str, ...], CsvRow], checked: dict[tuple[str, ...], CsvRow],
) -> tuple[tuple[str, set[tuple[str, ...]]], ...]:
    return (
        ("Outside sample", checked.keys() - selected.keys()),
        ("Not inspected", selected.keys() - checked.keys()),
        ("Matched", selected.keys() & checked.keys()),
    )


def review_weekly_serials(
    sample_path: Path, exports: _WeeklyExports,
) -> dict[tuple[str, ...], list[tuple[object, ...]]]:
    """Find differences by inspection, checking the frozen size of each planned pallet."""
    sample_rows, sample_headers = _read_export(
        sample_path, ("serial number",), aliases={"lot_id": "grn", "unit_id": "serial number"},
    )
    composite = "order line" in exports.headers
    if composite:
        _require_composite(sample_headers, require_item=True)
    else:
        for name in _COMPOSITE:
            if name in sample_headers:
                raise ValueError(
                    f"{sample_headers[name]}: Add Order Line and Inspection Item to the weekly inputs "
                    "to compare these inspection keys."
                )
    fields = _KEY + (_COMPOSITE if composite else ())
    expected = _serial_keys(sample_rows, fields, station=False)
    observed = _serial_keys(exports.station_rows, fields, station=True)
    review: dict[tuple[str, ...], list[tuple[object, ...]]] = defaultdict(list)
    planned = {
        (row["receipt no"], row["stratum"], *(row[name] for name in _COMPOSITE if composite)): row
        for row in exports.rows
    }
    inspections = {_inspection_key(pallet) for pallet in planned}
    frozen_counts: Counter[tuple[str, ...]] = Counter()
    planned_counts: Counter[tuple[str, ...]] = Counter()
    for inspection, serials in expected.items():
        for key, row in serials.items():
            if inspection not in inspections:
                raise ValueError(
                    f"{row.location('grn')}: No matching inspection in {exports.plan.name}. "
                    "Check the receipt, order line and inspection item or remove rows outside this run."
                )
            frozen_counts[key[:-1]] += 1
    for pallet, row in planned.items():
        inspection = _inspection_key(pallet)
        quantity = _count(row, "planned sample (ea)")
        planned_counts[inspection] += quantity
        frozen = frozen_counts[pallet]
        if frozen != quantity:
            review[inspection].append((
                pallet[1], None, f"Frozen sample count differs from plan ({frozen:,} frozen, {quantity:,} planned)",
                f"Plan line {row.line}",
            ))
    for inspection in sorted(expected.keys() | observed.keys()):
        selected = expected.get(inspection, {})
        checked = observed.get(inspection, {})
        differences = _serial_statuses(selected, checked)[:2]
        (_, outside), (_, missing) = differences
        # Missing results alone are expected while a correctly selected sample is unfinished.
        if (
            len(checked) < planned_counts[inspection]
            and not outside
            and inspection not in review
            and all(key[:-1] in planned for key in missing)
        ):
            continue
        for status, serials in differences:
            for key in sorted(serials):
                source = f"Station line {checked[key].line}" if status == "Outside sample" else (
                    f"Frozen list line {selected[key].line}"
                )
                review[inspection].append((key[1], key[-1], status, source))
    return review


def reconcile_serials(
    sample_path: Path, station_path: Path,
) -> tuple[str, list[tuple[str, str]], tuple[str, ...], list[tuple[object, ...]]]:
    """Report each selected or observed serial under its original inspection and pallet keys."""
    sample_rows, sample_headers = _read_export(
        sample_path, ("serial number",), aliases={"lot_id": "grn", "unit_id": "serial number"},
    )
    station_rows, station_headers = _read_export(
        station_path, ("serial number", "result"), optional=("inspection date",),
    )
    composite = any(field in headers for headers in (sample_headers, station_headers) for field in _COMPOSITE)
    fields = _KEY + (_COMPOSITE if composite else ())
    if composite:
        _require_composite(sample_headers, require_item=True)
        _require_composite(station_headers, require_item=True)
    if not (sample_rows or station_rows):
        raise ValueError(f"{sample_path}: Add at least one frozen serial or supply station results to compare.")

    expected = _serial_keys(sample_rows, fields, station=False)
    observed = _serial_keys(station_rows, fields, station=True)
    inspections = sorted(expected.keys() | observed.keys())
    needs_review = 0
    totals: Counter[str] = Counter()
    rows: list[tuple[object, ...]] = []
    for inspection in inspections:
        selected = expected.get(inspection, {})
        checked = observed.get(inspection, {})
        if selected.keys() != checked.keys():
            needs_review += 1
        for status, serials in _serial_statuses(selected, checked):
            totals[status] += len(serials)
            rows.extend((*serial, status) for serial in sorted(serials))

    noun = "inspection" if len(inspections) == 1 else "inspections"
    verb = "needs" if needs_review == 1 else "need"
    conclusion = (
        f"{needs_review:,} of {len(inspections):,} {noun} {verb} serial review. "
        f"{totals['Matched']:,} matched, {totals['Not inspected']:,} not inspected, "
        f"{totals['Outside sample']:,} outside the sample."
    )
    try:
        installed = version("lotbound")
    except PackageNotFoundError:
        installed = "Uninstalled source"
    metadata = [
        ("LotBound version", installed),
        ("Frozen sample list", sample_path.name),
        ("Station results", station_path.name),
        ("Count unit", "ea"),
    ]
    columns = (
        "GRN", "LPN", *(("Order Line", "Inspection Item") if composite else ()), "Serial Number", "Status",
    )
    return conclusion, metadata, columns, rows
