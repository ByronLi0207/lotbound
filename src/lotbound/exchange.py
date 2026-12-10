"""Read inspection plans and exchange versioned, exact audit certificates."""

import csv
import json
import re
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
_CSV_COUNT = re.compile(r"[0-9]{1,7}|[0-9]{1,3}(?:,[0-9]{3}){1,2}")
_CSV_BYTES = 128 * 1024
_CERTIFICATE_BYTES = 2 * 1024 * 1024


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as source:
        content = source.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"File exceeds the {limit:,}-byte limit.")
    return content


def _read_text(path: Path, limit: int, *, encoding: str = "utf-8-sig") -> str:
    return _read_bytes(path, limit).decode(encoding)


def _read_strata_csv(
    stream: TextIO, required: list[str], observations: Optional[list[int]] = None
) -> tuple[Stratum, ...]:
    source = iter(stream)
    first_line = next(source, "").removeprefix("\ufeff")
    reader = csv.reader(chain((first_line,), source), skipinitialspace=True, strict=True)
    lines = []
    record_line = 1

    def records() -> Iterator[tuple[int, list[str]]]:
        nonlocal record_line
        for row in reader:
            if row and (len(row) > 1 or row[0].strip()):
                yield record_line, row
            record_line = reader.line_num + 1

    source = records()
    try:
        header_line, header = next(source, (1, []))
        first_data_line = reader.line_num + 1
        columns = {}
        for index, cell in enumerate(header):
            name = cell.strip().casefold()
            if name in columns:
                raise ValueError(
                    f"CSV header at line {header_line}, column {index + 1} ({name!r}): "
                    "duplicate header. Give each column a unique name."
                )
            columns[name] = index
        for name in required:
            if name not in columns:
                raise ValueError(
                    f"CSV header at line {header_line}, column {name!r}: "
                    f"missing required header. Add a {name!r} column."
                )
        if required == _DESIGN_HEADER and "exceptions" in columns:
            raise ValueError(
                f"CSV header at line {header_line}, column {columns['exceptions'] + 1} ('exceptions'): "
                "remove this column for assess or use audit for observations."
            )

        def rows() -> Iterator[Stratum]:
            for line, row in source:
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
                            f"CSV line {line}, column {index + 1} ({name!r}): "
                            f"missing field. Enter {instruction}."
                        )
                    values[name] = row[index].strip()
                if len(row) < len(header) and required != _POPULATION_HEADER:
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
                    if _CSV_COUNT.fullmatch(count) is None:
                        kind = "positive" if name == "population" else "nonnegative"
                        raise ValueError(
                            f"CSV line {line}, column {index + 1} ({name!r}): "
                            f"expected a {kind} integer. "
                            'Put comma-grouped counts in double quotes, for example "1,250".'
                        )
                    counts[name] = int(count.replace(",", ""))
                findings = counts.get("exceptions", 0)
                if findings:
                    location = f"CSV line {line}, column {columns['exceptions'] + 1} ('exceptions')"
                    if findings > counts["sample"]:
                        raise ValueError(f"{location}: exception count cannot exceed the sample count.")
                    if observations is None:
                        raise ValueError(f"{location}: expected zero exceptions. Use audit for observations.")
                    observations.append(findings)
                lines.append(line)
                yield Stratum(values["stratum"], counts["population"], counts.get("sample", 0))

        return _validated_strata(rows(), locate_errors=True)
    except _StrataValidationError as error:
        if error.index is None:
            raise ValueError(
                f"CSV line {first_data_line}, column 'stratum': expected at least one data row."
            ) from None
        line = lines[error.index]
        column = columns[error.field] + 1
        detail = str(error)
        if error.previous_index is not None:
            detail += f" (first appeared on line {lines[error.previous_index]})"
        raise ValueError(f"CSV line {line}, column {column} ({error.field!r}): {detail}.") from None
    except csv.Error as error:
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
    path: Path, required: list[str], observations: Optional[list[int]] = None
) -> tuple[Stratum, ...]:
    try:
        stream = StringIO(_read_text(path, _CSV_BYTES, encoding="utf-8"), newline="")
        return _read_strata_csv(stream, required, observations)
    except UnicodeDecodeError as error:
        raise UnicodeDecodeError(
            error.encoding, error.object, error.start, error.end,
            f"{error.reason} in {path}. Save the file as UTF-8 CSV",
        ) from error
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def read_plan_file(path: Path) -> tuple[Stratum, ...]:
    return _read_strata_file(path, _PLAN_HEADER)


def read_observations_file(path: Path) -> tuple[tuple[Stratum, ...], int]:
    """Read a validated inspection CSV and its total count of findings."""
    observations: list[int] = []
    strata = _read_strata_file(path, _PLAN_HEADER, observations)
    return strata, sum(observations)


def read_design(stream: TextIO) -> tuple[Stratum, ...]:
    """Read three design columns: stratum, population and sample."""
    return _read_strata_csv(stream, _DESIGN_HEADER)


def read_design_file(path: Path) -> tuple[Stratum, ...]:
    return _read_strata_file(path, _DESIGN_HEADER)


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


def certificate_text(result: AuditResult, tolerance: Optional[int] = None) -> str:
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
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Unsupported certificate schema version.")
    fields = ["schema_version", "alpha", "strata", "upper", "first_excluded"]
    if version == 2:
        fields.append("tolerance_count")
    record = _record(payload, *fields)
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
    if version == 2:
        validate_tolerance(tolerance, sum(item.population for item in result.strata))
    return result, tolerance


def read_certificate(path: Path) -> AuditResult:
    """Independently check an audit certificate and return its calculated result."""
    result, _ = read_audit_record(path)
    return result
