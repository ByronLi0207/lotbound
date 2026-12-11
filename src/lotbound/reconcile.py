"""Reconcile weekly receiving exports against the preset pallet samples."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional, Union

from .exchange import CsvLocation, CsvRow, read_unit_rows
from .inspection import inspection_date
from .weekly import _WeeklyExports, _count


_KEY = ("grn", "lpn")
_COMPOSITE = ("order line", "inspection item")
_MISSING = "Missing"
_Pallet = tuple[str, ...]
_Reconciliation = tuple[str, list[tuple[str, str]], tuple[str, ...], list[tuple[object, ...]]]


@dataclass(frozen=True)
class _ExportCountRow(CsvRow):
    locations: dict[str, CsvLocation]

    def location(self, name: str) -> CsvLocation:
        return self.locations[name]


def _read_export(
    path: Path, required: tuple[str, ...], *, optional: tuple[str, ...] = (),
    aliases: Optional[dict[str, str]] = None,
    extra_headers: Optional[dict[str, str]] = None,
) -> tuple[list[CsvRow], dict[str, CsvLocation]]:
    headers: dict[str, CsvLocation] = {}
    header_aliases = {
        "receipt no": "grn", "receipt number": "grn", "pallet id": "lpn", "pallet number": "lpn",
        "stratum": "lpn", **(aliases or {}),
    }
    if "result" in required:
        header_aliases["inspection result"] = "result"
    rows = list(read_unit_rows(
        path, (*_KEY, *required), optional=(*_COMPOSITE, *optional),
        aliases=header_aliases,
        collapse_header_spaces=True, skip_blank_rows=True, header_locations=headers,
        allow_blank=("supplier lot",), extra_headers=extra_headers,
    ))
    return rows, headers


def _require_composite(
    headers: dict[str, CsvLocation], *, require_item: bool,
) -> None:
    header = headers["grn"]
    for name in _COMPOSITE if require_item else _COMPOSITE[:1]:
        if name not in headers:
            raise ValueError(
                f"{header.path}: CSV header at line {header.line}, column {name!r}: "
                f"Add {name.title()} to match the other receiving exports."
            )


def _pallet_key(row: CsvRow, fields: tuple[str, ...]) -> _Pallet:
    for name in fields:
        if not row[name].isprintable():
            raise ValueError(f"{row.location(name)}: Enter a key using printable characters.")
    return tuple(row[name] for name in fields)


def _unique_pallets(rows: list[CsvRow], fields: tuple[str, ...]) -> dict[_Pallet, CsvRow]:
    pallets = {}
    for row in rows:
        key = _pallet_key(row, fields)
        if key in pallets:
            raise ValueError(
                f"{row.location('lpn')}: Duplicate pallet key {key!r} (first on line {pallets[key].line}). "
                "Keep one row per pallet key."
            )
        pallets[key] = row
    return pallets


def _inspection_key(pallet: _Pallet) -> _Pallet:
    return (pallet[0], *pallet[2:])


def _source_cell(row: CsvRow, field: str) -> str:
    cell = row.location(field)
    return str(CsvLocation(Path(cell.path.name), cell.line, cell.column, cell.name))


def reconcile_receiving(
    wms_path: Path, station_path: Path, plan_path: Path,
) -> _Reconciliation:
    """Join all pallet keys, preserving mismatches for review before a handoff."""
    report = _reconcile(wms_path, station_path, plan_path, for_weekly=False)
    assert isinstance(report, tuple)
    return report


def reconcile_weekly_exports(
    wms_path: Path, station_path: Path, plan_path: Path, *,
    frozen_samples: Optional[Path] = None, include_failures: bool = False,
) -> _WeeklyExports:
    """Read a weekly snapshot and keep valid short samples for the handoff."""
    counts = _reconcile(
        wms_path, station_path, plan_path, for_weekly=True,
        frozen_samples=frozen_samples, include_failures=include_failures,
    )
    assert isinstance(counts, _WeeklyExports)
    return counts


def _reconcile(
    wms_path: Path, station_path: Path, plan_path: Path, *, for_weekly: bool,
    frozen_samples: Optional[Path] = None, include_failures: bool = False,
) -> Union[_Reconciliation, _WeeklyExports]:
    wms_rows, wms_headers = _read_export(
        wms_path, ("sku", "qty (ea)"), optional=("supplier lot",),
        aliases={
            "part no": "sku", "item number": "sku", "quantity (ea)": "qty (ea)",
            "population": "qty (ea)", "lot size (ea)": "qty (ea)",
        },
    )
    extra_headers: dict[str, str] = {}
    station_rows, station_headers = _read_export(
        station_path, ("serial number", "result"), optional=("inspection date",),
        extra_headers=extra_headers if frozen_samples is not None or include_failures else None,
    )
    plan_rows, plan_headers = _read_export(
        plan_path, ("sample",), optional=("population",),
        aliases={"lot size (ea)": "population", "qty (ea)": "population", "planned sample (ea)": "sample"},
    )
    if not (wms_rows or station_rows or plan_rows):
        raise ValueError(f"{wms_path}: Add at least one WMS pallet row below the CSV header.")

    composite = any(
        field in header for header in (wms_headers, station_headers, plan_headers) for field in _COMPOSITE
    )
    fields = _KEY + (_COMPOSITE if composite else ())
    wms_has_item = composite and "inspection item" in wms_headers
    if composite:
        _require_composite(wms_headers, require_item=False)
        _require_composite(station_headers, require_item=True)
        _require_composite(plan_headers, require_item=True)
    wms_fields = fields if not composite or wms_has_item else fields[:-1]
    wms = _unique_pallets(wms_rows, wms_fields)
    plan = _unique_pallets(plan_rows, fields)
    quantities = {}
    supplier_lots = any(row.values.get("supplier lot") for row in wms.values())
    for pallet, row in wms.items():
        for name in ("sku", "supplier lot"):
            value = row.values.get(name)
            if value and not value.isprintable():
                raise ValueError(f"{row.location(name)}: Enter an ID using printable characters.")
        quantity = _count(row, "qty (ea)")
        if not quantity:
            raise ValueError(f"{row.location('qty (ea)')}: Enter a pallet quantity above zero.")
        quantities[pallet] = quantity
    samples = {pallet: _count(row, "sample") for pallet, row in plan.items()}
    plan_quantities = {
        pallet: _count(row, "population") for pallet, row in plan.items() if "population" in row.values
    }

    station_first: dict[_Pallet, CsvRow] = {}
    inspected: Counter[_Pallet] = Counter()
    findings: Counter[_Pallet] = Counter()
    active_inspections = set()
    seen_serials: dict[_Pallet, CsvLocation] = {}
    for row in station_rows:
        pallet = _pallet_key(row, fields)
        serial, = _pallet_key(row, ("serial number",))
        inspection = _inspection_key(pallet)
        serial_key = (*inspection, serial)
        if serial_key in seen_serials:
            raise ValueError(
                f"{row.location('serial number')}: Duplicate station serial {serial!r} "
                f"(first on line {seen_serials[serial_key].line}). Keep one result per serial and inspection."
            )
        seen_serials[serial_key] = row.location("serial number")
        if "inspection date" in row.values:
            inspection_date(row)
        result = row["result"].casefold()
        if result not in ("pass", "fail"):
            raise ValueError(f"{row.location('result')}: Enter PASS or FAIL as recorded by the station.")
        station_first.setdefault(pallet, row)
        active_inspections.add(inspection)
        inspected[pallet] += 1
        findings[pallet] += result == "fail"

    if composite and not wms_has_item:
        items_by_line = defaultdict(dict)
        for grn, _, order_line, item in dict.fromkeys((*plan, *station_first)):
            items_by_line[grn, order_line][item] = None
        wms_matches = {
            (*key, item): key
            for key in wms
            for item in items_by_line.get(_inspection_key(key), (_MISSING,))
        }
    else:
        wms_matches = {key: key for key in wms}

    ready = []
    pending = []
    unmatched = []
    weekly_rows: list[CsvRow] = []
    for key in dict.fromkeys((*wms_matches, *plan, *station_first)):
        stock_key = wms_matches.get(key)
        stock = wms.get(stock_key) if stock_key is not None else None
        population = quantities.get(stock_key) if stock_key is not None else None
        preset = plan.get(key)
        sample = samples.get(key)
        actual = inspected[key]
        station = station_first.get(key)
        active = _inspection_key(key) in active_inspections
        issues = []
        if stock is None:
            source = preset or station
            assert source is not None
            issues.append(f"{_source_cell(source, 'lpn')}: Missing WMS pallet. Check the pallet key in {wms_path.name}.")
        if preset is None:
            source = stock or station
            assert source is not None
            issues.append(f"{_source_cell(source, 'lpn')}: Missing preset pallet. Check the pallet key in {plan_path.name}.")
        else:
            assert sample is not None
            preset_qty = plan_quantities.get(key)
            if stock is not None and preset_qty is not None and preset_qty != population:
                issues.append(
                    f"{_source_cell(preset, 'population')}: Preset quantity {preset_qty:,} differs from "
                    f"{population:,} at {_source_cell(stock, 'qty (ea)')}. Check the WMS and preset quantities."
                )
            check_qty = population if population is not None else preset_qty
            if check_qty is not None and sample > check_qty:
                issues.append(
                    f"{_source_cell(preset, 'sample')}: Planned sample exceeds the pallet quantity {check_qty:,}. "
                    "Check the preset sample and pallet quantity."
                )
            if frozen_samples is not None and check_qty is not None and actual > check_qty:
                assert station is not None
                issues.append(
                    f"{_source_cell(station, 'lpn')}: Found {actual:,} station results for "
                    f"{check_qty:,} units. Check the pallet quantity and station serials."
                )
            elif (actual > sample and frozen_samples is None) or (not for_weekly and active and actual < sample):
                location = _source_cell(station, "lpn") if station is not None else _source_cell(preset, "sample")
                result_label = "result" if actual == 1 else "results"
                issues.append(
                    f"{location}: Found {actual:,} station {result_label}, expected {sample:,}. "
                    f"Check the pallet key and missing or extra results in {station_path.name}."
                )
        if for_weekly:
            if issues:
                raise ValueError(" ".join(issues) + " Correct the source exports before writing the handoff.")
            assert stock is not None and preset is not None and population is not None and sample is not None
            result_location = station.location("lpn") if station is not None else preset.location("sample")
            values = {
                "receipt no": key[0], "stratum": key[1], "sku": stock["sku"],
                "population": str(population), "planned sample (ea)": str(sample), "sample": str(actual),
                "exceptions": str(findings[key]),
                "reconciliation": ("In progress" if active else "Pending") if actual != sample else "Matched",
            }
            locations = {
                "receipt no": preset.location("grn"), "stratum": preset.location("lpn"),
                "sku": stock.location("sku"), "population": stock.location("qty (ea)"),
                "planned sample (ea)": preset.location("sample"), "sample": result_location,
                "exceptions": result_location, "reconciliation": result_location,
            }
            if composite:
                values.update(zip(_COMPOSITE, key[2:]))
                locations.update((name, preset.location(name)) for name in _COMPOSITE)
            if "supplier lot" in stock.values:
                values["supplier lot"] = stock["supplier lot"]
            weekly_rows.append(_ExportCountRow(preset.path, preset.line, preset.columns, values, locations))
            continue
        stock_values = stock.values if stock is not None else {}
        supplier_lot = (stock_values.get("supplier lot", _MISSING),) if supplier_lots else ()
        row = (
            *key[:2], stock_values.get("sku", _MISSING), *key[2:], *supplier_lot,
            population if population is not None else _MISSING, sample if sample is not None else _MISSING,
            actual, findings[key],
        )
        if issues:
            unmatched.append((*row, " ".join(issues)))
        elif actual == 0 and sample:
            pending.append((*row, "Pending"))
        else:
            ready.append((*row, "Matched"))

    if for_weekly:
        headers = {**plan_headers, "receipt no": plan_headers["grn"]}
        return _WeeklyExports(
            weekly_rows, headers, wms_path, station_path, plan_path,
            station_rows, extra_headers, frozen_samples, include_failures or frozen_samples is not None,
        )

    rows = [*unmatched, *pending, *ready]
    noun = "row" if len(rows) == 1 else "rows"
    verb = "needs" if len(unmatched) == 1 else "need"
    conclusion = f"{len(unmatched):,} of {len(rows):,} pallet {noun} {verb} reconciliation."
    if pending:
        conclusion += f" {len(pending):,} pending."
    try:
        installed = version("lotbound")
    except PackageNotFoundError:
        installed = "Uninstalled source"
    metadata = [
        ("LotBound version", installed),
        ("WMS export", wms_path.name),
        ("Station results", station_path.name),
        ("Preset samples", plan_path.name),
        ("Count unit", "ea"),
    ]
    columns = (
        "GRN", "LPN", "SKU", *(("Order Line", "Inspection Item") if composite else ()),
        *(("Supplier Lot",) if supplier_lots else ()), "Lot Size (ea)", "Planned Sample (ea)",
        "Inspected (ea)", "Exceptions (ea)", "Reconciliation",
    )
    return conclusion, metadata, columns, rows
