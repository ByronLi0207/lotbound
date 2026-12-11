"""Read inspection plans and exchange versioned, exact audit certificates."""

import csv
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from fractions import Fraction
from io import StringIO
from itertools import chain
from pathlib import Path
from typing import Iterator, Optional, TextIO

from .core import (
    MAX_STRATA,
    AuditResult,
    Stratum,
    Witness,
    _StrataValidationError,
    _validated_strata,
    validate_tolerance,
    verify,
)


_POPULATION_HEADER = ["stratum", "population"]
_DESIGN_HEADER = [*_POPULATION_HEADER, "sample"]
_PLAN_HEADER = [*_DESIGN_HEADER, "exceptions"]
_WMS_OBSERVATION_HEADERS = {
    "stratum": "Zone", "population": "On Hand Units", "sample": "Counted Units",
    "exceptions": "Discrepancies",
}
_CSV_COUNT = re.compile(r"[+-]?(?:[0-9]{1,7}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2})(?:\.[0-9]+)?")
_CSV_BYTES = 128 * 1024
_CERTIFICATE_BYTES = 2 * 1024 * 1024
_INVALID_UTF8 = re.compile(r"[\udc80-\udcff]")
# Used only after a CSV syntax error, since csv.reader does not expose the field index.
_CSV_FIELD = re.compile(r' *(?:"(?:""|[^"])*"|[^ ",\r\n][^,\r\n]*|)(,|(?=\r|\n|\Z))')

ARCHIVE_LABELS = (
    ("receipt_no", "Receipt No"),
    ("part_no", "Part No"),
    ("inspection_item", "Inspection Item"),
    ("inspection_date", "Inspection Date"),
    ("measurement_unit", "Measurement Unit"),
    ("checklist_file", "Checklist File"),
    ("checklist_sha256", "Checklist SHA-256"),
    ("draw_seed", "Draw Seed"),
    ("design_file", "Design File"),
    ("results_file", "Results File"),
)


@dataclass(frozen=True)
class ArchiveRecord:
    receipt_no: str
    part_no: str
    inspection_item: str
    inspection_date: str
    measurement_unit: str
    checklist_file: str
    checklist_sha256: str
    draw_seed: str
    design_file: str
    results_file: str

    def __post_init__(self) -> None:
        for field, label in ARCHIVE_LABELS:
            value = getattr(self, field)
            if not isinstance(value, str) or not value or not value.isprintable() or value != value.strip():
                raise ValueError(f"Invalid {label}. Use nonempty printable text without surrounding spaces.")
            if field.endswith("_file") and (value in (".", "..") or "/" in value or "\\" in value):
                raise ValueError(f"Invalid {label}. Use a file name without a directory.")
        try:
            normalized_date = date.fromisoformat(self.inspection_date).isoformat()
        except ValueError:
            normalized_date = None
        if normalized_date != self.inspection_date:
            raise ValueError("Invalid Inspection Date. Use a calendar date in YYYY-MM-DD format.")
        if re.fullmatch(r"[0-9a-f]{64}", self.checklist_sha256) is None:
            raise ValueError("Invalid Checklist SHA-256. Use 64 lowercase hexadecimal digits.")
        if re.fullmatch(r"0|-?[1-9][0-9]*", self.draw_seed) is None:
            raise ValueError("Invalid Draw Seed. Use an integer string without leading zeroes.")


@dataclass(frozen=True)
class CsvLocation:
    path: Path
    line: int
    column: int
    name: str

    def __str__(self) -> str:
        return f"{self.path}: CSV line {self.line}, column {self.column} ({self.name!r})"


@dataclass(frozen=True)
class CsvRow:
    path: Path
    line: int
    columns: dict[str, int]
    values: dict[str, str]

    def __getitem__(self, name: str) -> str:
        return self.values[name]

    def location(self, name: str) -> CsvLocation:
        return CsvLocation(self.path, self.line, self.columns[name] + 1, name)


@dataclass
class _DesignLocations:
    path: Path
    headers: dict[str, CsvLocation]
    fields: dict[tuple[str, str], CsvLocation]


@dataclass
class _LotColumn:
    path: Path
    first: Optional[tuple[CsvLocation, str]] = None


@dataclass
class _StrataColumns:
    requested: dict[str, str]
    option: str = "--columns"
    used: dict[str, str] = field(default_factory=dict, init=False)

    def select(
        self, header: list[str], columns: dict[str, int], line: int, required: list[str],
        *, lot_index: Optional[int],
    ) -> dict[str, str]:
        selected = {}
        occupied = {columns[name]: name for name in required if name in columns}
        defaults = _WMS_OBSERVATION_HEADERS if required == _PLAN_HEADER else {}
        if lot_index is not None:
            occupied[lot_index] = "lot_id"
        for name in required:
            if name in columns:
                continue
            source = self.requested.get(name, defaults.get(name))
            if source is None:
                continue
            index = columns.get(source.casefold())
            if index is None:
                if name in self.requested:
                    raise ValueError(
                        f"CSV header at line {line}, column {name!r}: {self.option} mapped to {source!r}, "
                        f"which was not found. Use an existing CSV header or add {source!r}."
                    )
                continue
            if index in occupied:
                raise ValueError(
                    f"CSV header at line {line}, column {index + 1} ({header[index].strip()!r}): "
                    f"already used for {occupied[index]!r}. Use a separate column for {name!r}."
                )
            selected[name] = index
            occupied[index] = name
        columns.update(selected)
        if selected:
            self.used = {name: header[columns[name]].strip() for name in required if name in columns}
        return {name: header[index].strip() for name, index in selected.items()}


def _track_record_lines(source: Iterator[str], record: list[str]) -> Iterator[str]:
    for line in source:
        record.append(line)
        yield line


def _invalid_workflow_csv(line: int, record: list[str], error: csv.Error) -> ValueError:
    raw = "".join(record)
    column = 1
    offset = 0
    while True:
        field = _CSV_FIELD.match(raw, offset)
        if field is None or not field.group(1) or field.end() - offset > csv.field_size_limit():
            break
        column += 1
        offset = field.end()
    return ValueError(
        f"CSV line {line}, column {column}: Invalid CSV ({error}). "
        "Check the field and use matching double quotes around values with commas. "
        "Follow a closing quote with a comma or the end of the row."
    )


def _invalid_csv_encoding(row: list[str], line: int, header: Optional[list[str]] = None) -> Optional[str]:
    for index, value in enumerate(row):
        if _INVALID_UTF8.search(value):
            name = f" ({header[index].strip().casefold()!r})" if header and index < len(header) else ""
            return f"CSV line {line}, column {index + 1}{name}: invalid UTF-8. Save the file as UTF-8 CSV."
    return None


def read_unit_rows(
    path: Path, required: tuple[str, ...], *, optional: tuple[str, ...] = (),
    collapse_header_spaces: bool = False, aliases: Optional[dict[str, str]] = None,
    skip_blank_rows: bool = False, allow_blank: tuple[str, ...] = (),
    header_locations: Optional[dict[str, CsvLocation]] = None,
    extra_headers: Optional[dict[str, str]] = None,
    preserve_fields: tuple[str, ...] = (),
    fallback_headers: Optional[dict[str, str]] = None,
) -> Iterator[CsvRow]:
    """Stream named fields and their locations. Collect extra columns on request."""
    with path.open("r", encoding="utf-8-sig", errors="surrogateescape", newline="") as stream:
        record: list[str] = []
        reader = csv.reader(_track_record_lines(iter(stream), record), skipinitialspace=True, strict=True)
        header = None
        columns = {}
        fields = required
        try:
            while True:
                line = reader.line_num + 1
                record.clear()
                row = next(reader, None)
                if row is None:
                    break
                if len(record) == 1 and not record[0].strip():
                    continue
                if skip_blank_rows and not any(value.strip() for value in row):
                    continue
                encoding_error = _invalid_csv_encoding(row, line, header)
                if encoding_error is not None:
                    raise ValueError(f"{path}: {encoding_error}")
                if header is None:
                    header = [
                        (" ".join(value.split()) if collapse_header_spaces else value.strip()).casefold()
                        for value in row
                    ]
                    for index, name in enumerate(header):
                        if aliases is not None:
                            name = aliases.get(name, name)
                        if name in columns:
                            raise ValueError(
                                f"{CsvLocation(path, line, index + 1, header[index])}: "
                                "duplicate header. Give each column a unique name."
                            )
                        columns[name] = index
                    if fallback_headers:
                        # A raw copy may share a source with a semantic field.
                        occupied = {
                            columns[name]: name for name in (*required, *optional)
                            if name in columns and name not in preserve_fields
                        }
                        selected = {}
                        for name, source in fallback_headers.items():
                            if name in columns:
                                continue
                            index = columns.get(source.casefold())
                            if index is None:
                                raise ValueError(
                                    f"{path}: CSV header at line {line}: mapped header {source!r} "
                                    f"for {name!r} was not found. Use an existing CSV header."
                                )
                            if index in occupied:
                                raise ValueError(
                                    f"{CsvLocation(path, line, index + 1, row[index].strip())}: "
                                    f"already used for {occupied[index]!r}. Use a separate column for {name!r}."
                                )
                            selected[name] = index
                            occupied[index] = name
                        columns.update(selected)
                    missing = [name for name in required if name not in columns]
                    if missing:
                        expected = []
                        for name in missing:
                            alternatives = [alias for alias, target in (aliases or {}).items() if target == name]
                            expected.append(" or ".join(repr(label) for label in (name, *alternatives)))
                        raise ValueError(
                            f"{path}: CSV header at line {line}: missing required headers. "
                            f"Rename or add columns for {', '.join(expected)}."
                        )
                    if header_locations is not None:
                        header_locations.update(
                            (name, CsvLocation(path, line, index + 1, header[index]))
                            for name, index in columns.items()
                        )
                    fields += tuple(name for name in optional if name in columns)
                    if extra_headers is not None:
                        extra_headers.update(
                            (name, row[index].strip()) for name, index in columns.items() if name not in fields
                        )
                    continue
                if len(row) > len(header):
                    raise ValueError(
                        f"{path}: CSV line {line}, column {len(header) + 1}: unexpected field. "
                        "Quote values with commas, remove extra fields, or add matching headers."
                    )
                values = {}
                for name in fields:
                    index = columns[name]
                    value = row[index] if index < len(row) else ""
                    if name not in preserve_fields:
                        value = value.strip()
                    if not value and name not in allow_blank and name not in preserve_fields:
                        raise ValueError(
                            f"{CsvLocation(path, line, index + 1, name)}: "
                            f"missing field. Enter a value in the {name!r} column."
                        )
                    values[name] = value
                if extra_headers is not None:
                    for name in extra_headers:
                        index = columns[name]
                        if index < len(row) and row[index].strip():
                            values[name] = row[index].strip()
                yield CsvRow(path, line, columns, values)
        except csv.Error as error:
            raise ValueError(f"{path}: {_invalid_workflow_csv(line, record, error)}") from None
        if header is None:
            names = ", ".join(required)
            raise ValueError(
                f"{path}: CSV header at line 1, column 1: missing header. "
                f"Add the required columns: {names}."
            )


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as source:
        content = source.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"File exceeds the {limit:,}-byte limit.")
    return content


def _read_text(path: Path, limit: int) -> str:
    return _read_bytes(path, limit).decode("utf-8-sig")


def _read_strata_csv(
    stream: TextIO, required: list[str], observations: Optional[list[int]] = None,
    *, locations: Optional[_DesignLocations] = None, lot: Optional[_LotColumn] = None,
    missing_exceptions_hint: Optional[str] = None,
    column_mapping: Optional[_StrataColumns] = None,
) -> tuple[Stratum, ...]:
    source = iter(stream)
    first_line = next(source, "").removeprefix("\ufeff")
    record: list[str] = []
    csv_source: Iterator[str] = chain((first_line,), source)
    track_records = locations is not None or column_mapping is not None
    if track_records:
        csv_source = _track_record_lines(csv_source, record)
    reader = csv.reader(csv_source, skipinitialspace=True, strict=True)
    lines = []
    record_line = 1

    def records() -> Iterator[tuple[int, list[str]]]:
        nonlocal record_line
        for row in reader:
            if track_records:
                has_data = len(record) > 1 or bool(record[0].strip())
            else:
                has_data = bool(row) and (len(row) > 1 or bool(row[0].strip()))
            if has_data:
                yield record_line, row
            record_line = reader.line_num + 1
            record.clear()

    source = records()
    try:
        header_line, header = next(source, (1, []))
        first_data_line = reader.line_num + 1
        if track_records:
            encoding_error = _invalid_csv_encoding(header, header_line)
            if encoding_error is not None:
                raise ValueError(encoding_error)
        columns = {}
        for index, cell in enumerate(header):
            name = cell.strip().casefold()
            if name in columns:
                raise ValueError(
                    f"CSV header at line {header_line}, column {index + 1} ({name!r}): "
                    "duplicate header. Give each column a unique name."
                )
            columns[name] = index
        lot_index = columns.get("lot_id") if lot is not None else None
        aliases = (column_mapping.select(header, columns, header_line, required, lot_index=lot_index)
                   if column_mapping is not None else {})
        for name in required:
            if name not in columns:
                fix = f"Add a {name!r} column."
                if name == "exceptions" and missing_exceptions_hint is not None:
                    fix = missing_exceptions_hint
                elif column_mapping is not None:
                    if required == _PLAN_HEADER:
                        fix = f"Use {name!r} or {_WMS_OBSERVATION_HEADERS[name]!r}, or pass --columns."
                    else:
                        fix = f"Add a {name!r} column or pass {column_mapping.option}."
                raise ValueError(
                    f"CSV header at line {header_line}, column {name!r}: "
                    f"missing required header. {fix}"
                )
            if locations is not None:
                locations.headers[name] = CsvLocation(locations.path, header_line, columns[name] + 1, name)
        if required == _DESIGN_HEADER and "exceptions" in columns and locations is None:
            raise ValueError(
                f"CSV header at line {header_line}, column {columns['exceptions'] + 1} ('exceptions'): "
                "remove this column for assess or use audit for observations."
            )

        def rows() -> Iterator[Stratum]:
            for line, row in source:
                if track_records:
                    encoding_error = _invalid_csv_encoding(row, line, header)
                    if encoding_error is not None:
                        raise ValueError(encoding_error)
                if len(row) > len(header):
                    raise ValueError(
                        f"CSV line {line}, column {len(header) + 1}: unexpected field. "
                        'Put comma-grouped counts in double quotes, for example "1,250". '
                        "Remove extra fields or add matching headers."
                    )
                values = {}
                for name in required:
                    index = columns[name]
                    if index >= len(row) or not row[index].strip():
                        instruction = "a stratum name" if name == "stratum" else "the recorded count"
                        raise ValueError(
                            f"CSV line {line}, column {index + 1} ({aliases.get(name, name)!r}): "
                            f"missing field. Enter {instruction}."
                        )
                    values[name] = row[index].strip()
                if lot is not None and lot_index is not None:
                    lot_id = row[lot_index].strip() if lot_index < len(row) else ""
                    where = f"CSV line {line}, column {lot_index + 1} ('lot_id')"
                    if not lot_id:
                        raise ValueError(f"{where}: missing lot ID. Enter the lot ID in every row.")
                    if lot.first is None:
                        lot.first = CsvLocation(lot.path, line, lot_index + 1, "lot_id"), lot_id
                    elif lot_id != lot.first[1]:
                        first_location, first_id = lot.first
                        raise ValueError(
                            f"{where}: found lot {lot_id!r} after {first_id!r} on line {first_location.line}. "
                            "Use one lot ID throughout this file."
                        )
                if (len(row) < len(header) and required != _POPULATION_HEADER
                        and locations is None and (required != _PLAN_HEADER or column_mapping is None)):
                    index = len(row)
                    name = header[index].strip()
                    raise ValueError(
                        f"CSV line {line}, column {index + 1} ({name!r}): "
                        "missing field. Use an empty cell for missing extra data."
                    )
                counts = {}
                for name in required[1:]:
                    count = values[name]
                    index = columns[name]
                    kind = "positive" if name == "population" else "nonnegative"
                    expected = (f"CSV line {line}, column {index + 1} ({aliases.get(name, name)!r}): "
                                f"expected a {kind} integer.")
                    if _CSV_COUNT.fullmatch(count) is None:
                        raise ValueError(
                            f'{expected} Use digits without commas, or quote a grouped count like "1,250". '
                            "Start with one to three digits and no leading zero. "
                            "Use exactly three digits in each later group."
                        )
                    number = count.replace(",", "")
                    whole, _, fraction = number.partition(".")
                    if fraction.rstrip("0"):
                        raise ValueError(f"{expected} {number!r} has a nonzero fractional part. "
                                         "Enter the recorded whole count.")
                    integer = int(whole)
                    if integer < 0:
                        fix = "a count above zero" if name == "population" else "a count of zero or more"
                        raise ValueError(f"{expected} Enter {fix}.")
                    counts[name] = integer
                findings = counts.get("exceptions", 0)
                if findings:
                    label = aliases.get("exceptions", "exceptions")
                    location = f"CSV line {line}, column {columns['exceptions'] + 1} ({label!r})"
                    if findings > counts["sample"]:
                        raise ValueError(f"{location}: exception count cannot exceed the sample count.")
                    if observations is None:
                        raise ValueError(f"{location}: expected zero exceptions. Use audit for observations.")
                    observations.append(findings)
                lines.append(line)
                if locations is not None:
                    for name in required:
                        locations.fields[(values["stratum"], name)] = CsvLocation(
                            locations.path, line, columns[name] + 1, name
                        )
                yield Stratum(values["stratum"], counts["population"], counts.get("sample", 0))

        return _validated_strata(rows(), locate_errors=True)
    except _StrataValidationError as error:
        if error.index is None:
            fix = " Add the strata from the preset design." if locations is not None else ""
            raise ValueError(
                f"CSV line {first_data_line}, column 'stratum': expected at least one data row.{fix}"
            ) from None
        line = lines[error.index]
        column = columns[error.field] + 1
        detail = str(error)
        if error.previous_index is not None:
            detail += f" (first appeared on line {lines[error.previous_index]})"
        fix = " Correct the indicated field in the design CSV." if locations is not None else ""
        label = aliases.get(error.field, error.field)
        raise ValueError(f"CSV line {line}, column {column} ({label!r}): {detail}.{fix}") from None
    except csv.Error as error:
        if track_records:
            raise _invalid_workflow_csv(record_line, record, error) from None
        location = f"line {record_line}"
        if reader.line_num > record_line:
            location += f" (read through line {reader.line_num})"
        raise ValueError(
            f"Invalid CSV at {location}: {error}. Check the recorded fields and matching double quotes."
        ) from None


def read_plan(stream: TextIO) -> tuple[Stratum, ...]:
    """Read four required CSV columns and require zero reported exceptions."""
    return _read_strata_csv(stream, _PLAN_HEADER)


def _read_strata_file(
    path: Path, required: list[str], observations: Optional[list[int]] = None,
    *, locations: Optional[_DesignLocations] = None, lot: Optional[_LotColumn] = None,
    missing_exceptions_hint: Optional[str] = None,
    column_mapping: Optional[_StrataColumns] = None,
) -> tuple[Stratum, ...]:
    try:
        raw = _read_bytes(path, _CSV_BYTES)
        track_records = locations is not None or column_mapping is not None
        encoding_errors = "surrogateescape" if track_records else "strict"
        stream = StringIO(raw.decode("utf-8", errors=encoding_errors), newline="")
        return _read_strata_csv(
            stream, required, observations, locations=locations, lot=lot,
            missing_exceptions_hint=missing_exceptions_hint, column_mapping=column_mapping,
        )
    except UnicodeDecodeError as error:
        raise UnicodeDecodeError(
            error.encoding, error.object, error.start, error.end,
            f"{error.reason} in {path}. Save the file as UTF-8 CSV",
        ) from error
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def read_plan_file(
    path: Path, *, missing_exceptions_hint: Optional[str] = None,
    observation_columns: Optional[_StrataColumns] = None,
) -> tuple[Stratum, ...]:
    return _read_strata_file(path, _PLAN_HEADER, missing_exceptions_hint=missing_exceptions_hint,
                             column_mapping=observation_columns)


def read_observations_file(
    path: Path, *, lot: Optional[_LotColumn] = None,
    observation_columns: Optional[_StrataColumns] = None,
) -> tuple[tuple[Stratum, ...], int]:
    """Read a validated inspection CSV and its total count of findings."""
    observations: list[int] = []
    strata = _read_strata_file(path, _PLAN_HEADER, observations, lot=lot, column_mapping=observation_columns)
    return strata, sum(observations)


def read_audit_inputs(
    observations_path: Path, design_path: Path, *, observation_columns: Optional[_StrataColumns] = None,
    design_columns: Optional[_StrataColumns] = None, observed_lot: Optional[_LotColumn] = None,
) -> tuple[tuple[Stratum, ...], int, tuple[Stratum, ...]]:
    """Read paired audit inputs and check any declared lot IDs."""
    if observed_lot is None:
        observed_lot = _LotColumn(observations_path)
    design_lot = _LotColumn(design_path)
    plan, findings = read_observations_file(observations_path, lot=observed_lot,
                                            observation_columns=observation_columns)
    design = _read_strata_file(design_path, _DESIGN_HEADER, lot=design_lot, column_mapping=design_columns)
    if observed_lot.first is not None and design_lot.first is not None:
        observed_location, observed_id = observed_lot.first
        design_location, design_id = design_lot.first
        if observed_id != design_id:
            raise ValueError(
                f"{observed_location}: lot {observed_id!r} differs from lot {design_id!r} in {design_location}. "
                "Use the observations and design for the same lot."
            )
    return plan, findings, design


def read_design(stream: TextIO) -> tuple[Stratum, ...]:
    """Read three design columns: stratum, population and sample."""
    return _read_strata_csv(stream, _DESIGN_HEADER)


def read_design_file(path: Path) -> tuple[Stratum, ...]:
    return _read_strata_file(path, _DESIGN_HEADER)


def read_workflow_design(
    path: Path,
) -> tuple[tuple[Stratum, ...], dict[tuple[str, str], CsvLocation], CsvLocation]:
    """Read a preset design and the field locations used for reconciliation errors."""
    locations = _DesignLocations(path, {}, {})
    strata = _read_strata_file(path, _DESIGN_HEADER, locations=locations)
    return strata, locations.fields, locations.headers["stratum"]


def read_population_file(path: Path) -> tuple[Stratum, ...]:
    """Read a population export with stratum and population columns."""
    return _read_strata_file(path, _POPULATION_HEADER)


def _fraction_record(value: Fraction) -> dict:
    return {
        "numerator_hex": format(value.numerator, "x"),
        "denominator_hex": format(value.denominator, "x"),
    }


def _witness_record(witness: Optional[Witness]) -> Optional[dict]:
    if witness is None:
        return None
    return {
        "defects": list(witness.defects),
        "probability": _fraction_record(witness.probability),
    }


def certificate_text(
    result: AuditResult, tolerance: Optional[int] = None, *, archive: Optional[ArchiveRecord] = None,
) -> str:
    payload = {
        "schema_version": 1,
        "alpha": _fraction_record(result.alpha),
        "strata": [
            {"name": item.name, "population": item.population, "sample": item.sample}
            for item in result.strata
        ],
        "upper": _witness_record(result.upper),
        "first_excluded": _witness_record(result.first_excluded),
    }
    if tolerance is not None:
        validate_tolerance(tolerance, sum(item.population for item in result.strata))
        payload["schema_version"] = 2
        payload["tolerance_count"] = tolerance
    if archive is not None:
        if tolerance is None:
            raise ValueError("An archive certificate requires a preset tolerance.")
        payload["schema_version"] = 3
        payload["inspection"] = asdict(archive)
    # ASCII JSON has one UTF-8 byte per character, including the final newline.
    text = json.dumps(payload, ensure_ascii=True, indent=2) + "\n"
    if len(text) > _CERTIFICATE_BYTES:
        raise ValueError(f"Certificate exceeds the {_CERTIFICATE_BYTES:,}-byte limit.")
    return text


def _unique_keys(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Certificate has a duplicate JSON key.")
        result[key] = value
    return result


def _record(value: object, *keys: str) -> dict:
    if not isinstance(value, dict) or value.keys() != set(keys):
        raise ValueError("Invalid certificate fields.")
    return value


def _parse_fraction(value: object) -> Fraction:
    record = _record(value, "numerator_hex", "denominator_hex")
    digits = [record["numerator_hex"], record["denominator_hex"]]
    if any(not isinstance(part, str) or re.fullmatch(r"0|[1-9a-f][0-9a-f]*", part) is None
           for part in digits):
        raise ValueError("Certificate fractions must use lowercase hexadecimal integers.")
    numerator, denominator = (int(part, 16) for part in digits)
    if denominator == 0:
        raise ValueError("Certificate fractions require a positive denominator.")
    fraction = Fraction(numerator, denominator)
    if fraction.numerator != numerator or fraction.denominator != denominator:
        raise ValueError("Certificate fractions must be reduced.")
    return fraction


def _parse_witness(value: object) -> Witness:
    record = _record(value, "defects", "probability")
    defects = record["defects"]
    if not isinstance(defects, list) or len(defects) > MAX_STRATA:
        raise ValueError("Certificate witness has invalid defect counts.")
    return Witness(tuple(defects), _parse_fraction(record["probability"]))


def read_audit_record(path: Path) -> tuple[AuditResult, Optional[int]]:
    """Check an audit certificate and read its preset tolerance, if recorded."""
    try:
        payload = json.loads(_read_text(path, _CERTIFICATE_BYTES), object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Invalid certificate JSON.") from error
    version = payload.get("schema_version") if isinstance(payload, dict) else None
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("Unsupported certificate schema version.")
    fields = ["schema_version", "alpha", "strata", "upper", "first_excluded"]
    if version >= 2:
        fields.append("tolerance_count")
    if version == 3:
        fields.append("inspection")
    record = _record(payload, *fields)
    if version == 3:
        ArchiveRecord(**_record(record["inspection"], *(field for field, _ in ARCHIVE_LABELS)))
    strata = record["strata"]
    if not isinstance(strata, list) or not 1 <= len(strata) <= MAX_STRATA:
        raise ValueError("Certificate has invalid strata.")
    first_excluded = record["first_excluded"]
    result = AuditResult(
        tuple(Stratum(**_record(item, "name", "population", "sample")) for item in strata),
        _parse_fraction(record["alpha"]),
        _parse_witness(record["upper"]),
        None if first_excluded is None else _parse_witness(first_excluded),
    )
    if not verify(result):
        raise ValueError("Certificate failed its allocation, probability or risk check.")
    tolerance = record.get("tolerance_count")
    if version >= 2:
        validate_tolerance(tolerance, sum(item.population for item in result.strata))
    return result, tolerance


def read_certificate(path: Path) -> AuditResult:
    """Independently check an audit certificate and return its calculated result."""
    result, _ = read_audit_record(path)
    return result
