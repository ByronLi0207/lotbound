"""Draw unit checklists and reconcile completed inspections."""

from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path
from random import Random
from typing import Iterator, Optional

from .core import MAX_POPULATION, Stratum
from .exchange import CsvLocation, CsvRow, read_unit_rows, read_workflow_design


UNIT_COLUMNS = ("lot_id", "stratum", "unit_id")
RESULT_COLUMNS = ("unit_id", "result")
OBSERVATION_COLUMNS = ("stratum", "population", "sample", "exceptions")
_RECEIPT_FIELDS = ("receipt no", "part no", "inspection item", "inspection date", "measurement unit")


def read_receipt_details(path: Path, lot: Optional[str]) -> dict[str, str]:
    """Read the one receiving record for a reconciled checklist."""
    with closing(read_unit_rows(path, _RECEIPT_FIELDS, collapse_header_spaces=True)) as rows:
        row = next(rows, None)
        if row is None:
            raise ValueError(f"{path}: Add one inspection record below the CSV header.")
        extra = next(rows, None)
        if extra is not None:
            raise ValueError(f"{extra.location('receipt no')}: Keep one inspection record per file.")
    for name in _RECEIPT_FIELDS:
        if not row[name].isprintable():
            raise ValueError(f"{row.location(name)}: Enter a value using printable characters.")
    if lot is None:
        raise ValueError(f"{row.location('receipt no')}: Use a checklist with at least one selected unit.")
    if row["receipt no"] != lot:
        raise ValueError(
            f"{row.location('receipt no')}: Receipt {row['receipt no']!r} differs from checklist lot {lot!r}. "
            "Use the inspection record for the checklist lot."
        )
    values = {name.replace(" ", "_"): row[name] for name in _RECEIPT_FIELDS}
    values["inspection_date"] = inspection_date(row)
    return values


def inspection_date(row: CsvRow, *, day_first: bool = False) -> str:
    value = row["inspection date"]
    local_pattern = "%d/%m/%Y" if day_first else "%m/%d/%Y"
    patterns = ("%Y-%m-%d", "%Y/%m/%d", local_pattern)
    if day_first and (not value.isascii() or any(character.isspace() for character in value)):
        patterns = ()
    for pattern in patterns:
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    local_format = "day-first D/M/YYYY" if day_first else "month-first M/D/YYYY"
    message = f"Enter a valid date as YYYY-MM-DD, YYYY/MM/DD, or {local_format} (received {value!r})."
    if not day_first:
        message += " For day-first exports, convert the entire date column to YYYY-MM-DD."
    raise ValueError(f"{row.location('inspection date')}: {message}")


def _read_lot_units(
    path: Path, design: Optional[Path] = None, count_column: str = "population", *,
    keep_columns: tuple[str, ...] = (),
    frame_columns: Optional[dict[str, str]] = None,
) -> tuple[tuple[Stratum, ...], Optional[str], dict[str, tuple[str, CsvLocation, tuple[str, ...]]]]:
    strata = ()
    expected = {}
    if design is not None:
        strata, locations, design_header = read_workflow_design(design)
        expected = {s.name: s.sample if count_column == "sample" else s.population for s in strata}
    lot_id = None
    units = {}
    counts: Counter[str] = Counter()
    for row in read_unit_rows(
        path, UNIT_COLUMNS + keep_columns, preserve_fields=keep_columns, fallback_headers=frame_columns,
    ):
        lot, stratum, unit = (row[name] for name in UNIT_COLUMNS)
        for name, value in (("lot_id", lot), ("unit_id", unit)):
            if not value.isprintable():
                raise ValueError(f"{row.location(name)}: Enter an ID using printable characters.")
        if lot_id is None:
            lot_id = lot
        if lot != lot_id:
            raise ValueError(
                f"{row.location('lot_id')}: Found lot {lot!r} after lot {lot_id!r}. "
                "Use a separate file for each lot."
            )
        if unit in units:
            _, first, _ = units[unit]
            raise ValueError(
                f"{row.location('unit_id')}: Duplicate unit ID {unit!r} (first on line {first.line}). "
                "Keep one row per unit and use unique IDs."
            )
        if design is not None:
            if stratum not in expected:
                raise ValueError(
                    f"{row.location('stratum')}: Stratum {stratum!r} is missing from {design_header}. "
                    "Check the stratum name and use the matching design."
                )
            counts[stratum] += 1
            if counts[stratum] > expected[stratum]:
                raise ValueError(
                    f"{row.location('stratum')}: Too many units for {stratum!r}. "
                    f"{locations[stratum, count_column]} expects {expected[stratum]:,}. "
                    "Check the export against the design."
                )
        elif len(units) >= MAX_POPULATION:
            raise ValueError(
                f"{row.location('unit_id')}: A frame can contain at most {MAX_POPULATION:,} units."
            )
        units[unit] = (stratum, row.location("unit_id"), tuple(row[name] for name in keep_columns))

    for stratum, count in expected.items():
        if counts[stratum] != count:
            raise ValueError(
                f"{locations[stratum, count_column]}: Expected {count:,} units for {stratum!r}, "
                f"found {counts[stratum]:,} in {path}. Check for missing units or use the matching design."
            )
    return strata, lot_id, units


def read_frame_populations(frame: Path, *, columns: Optional[dict[str, str]] = None) -> tuple[Stratum, ...]:
    """Count one row per unique unit in a complete, single-lot frame."""
    _, _, units = _read_lot_units(frame, frame_columns=columns)
    if not units:
        raise ValueError(f"{frame}: Add at least one unit below the frame header.")
    populations = Counter(stratum for stratum, _, _ in units.values())
    return tuple(Stratum(name, population, 0) for name, population in populations.items())


def _sample_units(ids: list[str], count: int, rng: Random) -> Iterator[str]:
    # random() has a reproducibility guarantee across Python versions. Reject
    # the short tail of its 53-bit range so every remaining index is equally likely.
    width = 1 << 53
    for index in range(count):
        remaining = len(ids) - index
        limit = width - width % remaining
        value = int(rng.random() * width)
        while value >= limit:
            value = int(rng.random() * width)
        selected = index + value % remaining
        ids[index], ids[selected] = ids[selected], ids[index]
        yield ids[index]


def draw_checklist(
    frame: Path, design: Path, seed: int, *, keep_columns: tuple[str, ...] = (),
    frame_columns: Optional[dict[str, str]] = None,
) -> tuple[str, int, list[tuple[str, int]], Iterator[tuple[str, ...]]]:
    strata, lot_id, units = _read_lot_units(frame, design, keep_columns=keep_columns, frame_columns=frame_columns)
    assert lot_id is not None  # A validated design has a positive population.
    by_stratum: dict[str, list[str]] = {s.name: [] for s in strata}
    for unit, (stratum, _, _) in units.items():
        by_stratum[stratum].append(unit)
    counts = sorted((s.name, s.sample) for s in strata)

    def checklist() -> Iterator[tuple[str, ...]]:
        rng = Random(seed)
        for stratum, count in counts:
            if count:
                for unit in _sample_units(sorted(by_stratum[stratum]), count, rng):
                    yield lot_id, stratum, unit, *units[unit][2]

    return lot_id, len(units), counts, checklist()


def tally_results(
    checklist: Path, results: Path, design: Path, *, result_columns: Optional[dict[str, str]] = None,
) -> tuple[Optional[str], list[tuple[str, int, int, int]]]:
    lot_id, counts, _ = tally_checklist(checklist, results, design, result_columns=result_columns)
    return lot_id, counts


def tally_checklist(
    checklist: Path, results: Path, design: Path, *, result_columns: Optional[dict[str, str]] = None,
    pass_fail: bool = False, exceptions_only: bool = False, keep_columns: tuple[str, ...] = (),
) -> tuple[Optional[str], list[tuple[str, int, int, int]], list[tuple[str, ...]]]:
    """Reconcile all results before returning counts and any requested exception rows."""
    strata, lot_id, units = _read_lot_units(checklist, design, "sample", keep_columns=keep_columns)
    seen: dict[str, CsvLocation] = {}
    exceptions: Counter[str] = Counter()
    failed_units: set[str] = set()
    aliases = {"pass": "ok", "fail": "exception"} if pass_fail else {}
    for row in read_unit_rows(results, RESULT_COLUMNS, optional=("lot_id",), fallback_headers=result_columns):
        result_lot = row.values.get("lot_id")
        if lot_id is not None and result_lot is not None and result_lot != lot_id:
            raise ValueError(
                f"{row.location('lot_id')}: Found lot {result_lot!r} in the results for checklist {checklist}. "
                f"Use results from lot {lot_id!r}."
            )
        unit = row["unit_id"]
        if unit in seen:
            raise ValueError(
                f"{row.location('unit_id')}: Duplicate result for {unit!r} (first on line {seen[unit].line}). "
                "Keep one result per checklist unit."
            )
        if unit not in units:
            raise ValueError(
                f"{row.location('unit_id')}: Unit {unit!r} is outside checklist {checklist}. "
                "Correct the ID or remove the extra result."
            )
        status = row["result"].casefold()
        result = aliases.get(status, status)
        if result not in ("ok", "exception"):
            allowed = "'ok', 'exception', 'pass' or 'fail'" if pass_fail else "'ok' or 'exception'"
            raise ValueError(f"{row.location('result')}: Use {allowed}, received {row['result']!r}.")
        if result == "exception":
            exceptions[units[unit][0]] += 1
            if exceptions_only:
                failed_units.add(unit)
        seen[unit] = row.location("unit_id")

    for unit, (_, location, _) in units.items():
        if unit not in seen:
            raise ValueError(
                f"{location}: Missing inspection result for {unit!r} in {results}. "
                "Add one row for this unit with its recorded result."
            )
    counts = [(s.name, s.population, s.sample, exceptions[s.name]) for s in strata]
    exception_rows = []
    if lot_id is not None and failed_units:
        exception_rows = [
            (lot_id, stratum, unit, *values)
            for unit, (stratum, _, values) in units.items() if unit in failed_units
        ]
    return lot_id, counts, exception_rows
