"""Compare frozen receiving samples with station results by serial."""

from collections import Counter, defaultdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .exchange import CsvLocation, CsvRow
from .inspection import inspection_date
from .reconcile import _COMPOSITE, _KEY, _inspection_key, _pallet_key, _read_export, _require_composite


def _serial_keys(
    rows: list[CsvRow], fields: tuple[str, ...], *, station: bool,
) -> dict[tuple[str, ...], set[tuple[str, ...]]]:
    inspections: dict[tuple[str, ...], set[tuple[str, ...]]] = defaultdict(set)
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
        inspections[inspection].add((*pallet, serial))
    return inspections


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
        selected = expected.get(inspection, set())
        checked = observed.get(inspection, set())
        if selected != checked:
            needs_review += 1
        for status, serials in (
            ("Outside sample", checked - selected),
            ("Not inspected", selected - checked),
            ("Matched", selected & checked),
        ):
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
