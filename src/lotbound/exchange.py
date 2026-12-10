"""Read inspection plans and exchange versioned, exact audit certificates."""

import csv
import json
import re
from fractions import Fraction
from hashlib import sha256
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
    verify,
)


_DESIGN_HEADER = ["stratum", "population", "sample"]
_PLAN_HEADER = [*_DESIGN_HEADER, "exceptions"]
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


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _read_strata_csv(stream: TextIO, *, observed: bool) -> tuple[Stratum, ...]:
    header = _PLAN_HEADER if observed else _DESIGN_HEADER
    field_count = "four" if observed else "three"
    label = "CSV plan" if observed else "CSV design"
    source = iter(stream)
    first_line = next(source, "").removeprefix("\ufeff")
    reader = csv.reader(chain((first_line,), source), strict=True)
    lines = []

    def rows() -> Iterator[Stratum]:
        next_line = reader.line_num + 1
        for row in reader:
            line = next_line
            next_line = reader.line_num + 1
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f"CSV line {line}: expected {field_count} fields.")
            name, *counts = row
            if any(re.fullmatch(r"[0-9]{1,7}", count.strip()) is None for count in counts):
                raise ValueError(f"CSV line {line}: use nonnegative integer counts.")
            population, sample, *exceptions = (int(count) for count in counts)
            if exceptions and exceptions[0] != 0:
                raise ValueError(f"CSV line {line}: every stratum must report zero exceptions.")
            lines.append(line)
            yield Stratum(name.strip(), population, sample)

    try:
        if next(reader, None) != header:
            raise ValueError(f"CSV header must be {','.join(header)}.")
        return _validated_strata(rows(), locate_errors=True)
    except _StrataValidationError as error:
        location = label if error.index is None else f"CSV line {lines[error.index]}"
        detail = str(error)
        if error.previous_index is not None:
            detail += f" (first appeared on line {lines[error.previous_index]})"
        raise ValueError(f"{location}: {detail}.") from None
    except csv.Error as error:
        raise ValueError(f"Invalid CSV at line {reader.line_num}: {error}.") from None


def read_plan(stream: TextIO) -> tuple[Stratum, ...]:
    """Read four required CSV columns and require zero reported exceptions."""
    return _read_strata_csv(stream, observed=True)


def _read_strata_file(path: Path, *, observed: bool) -> tuple[Stratum, ...]:
    try:
        stream = StringIO(_read_text(path, _CSV_BYTES, encoding="utf-8"), newline="")
        return _read_strata_csv(stream, observed=observed)
    except UnicodeDecodeError as error:
        raise UnicodeDecodeError(
            error.encoding, error.object, error.start, error.end, f"{error.reason} in {path}"
        ) from error
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def read_plan_file(path: Path) -> tuple[Stratum, ...]:
    return _read_strata_file(path, observed=True)


def read_design(stream: TextIO) -> tuple[Stratum, ...]:
    """Read three design columns: stratum, population and sample."""
    return _read_strata_csv(stream, observed=False)


def read_design_file(path: Path) -> tuple[Stratum, ...]:
    return _read_strata_file(path, observed=False)


def read_population_file(path: Path) -> tuple[Stratum, ...]:
    """Read a population export with stratum and population columns."""
    try:
        stream = StringIO(_read_text(path, _CSV_BYTES), newline="")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: expected a UTF-8 CSV file.") from error
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error

    reader = csv.reader(stream, strict=True)

    def records() -> Iterator[tuple[int, list[str]]]:
        line = 1
        for row in reader:
            if row and (len(row) > 1 or row[0].strip()):
                yield line, row
            line = reader.line_num + 1

    source = records()
    required = ("stratum", "population")
    lines = []
    try:
        header_line, header = next(source, (1, []))
        columns = {}
        for index, cell in enumerate(header):
            name = cell.strip().casefold()
            if name in columns:
                raise ValueError(f"CSV line {header_line}, column {index + 1}: duplicate header {name!r}.")
            columns[name] = index
        for name in required:
            if name not in columns:
                raise ValueError(f"CSV line {header_line}, column {name!r}: missing required header.")

        def strata() -> Iterator[Stratum]:
            for line, row in source:
                if len(row) > len(header):
                    raise ValueError(
                        f"CSV line {line}, column {len(header) + 1}: unexpected field. "
                        'Put comma-grouped counts in double quotes, for example "1,250".'
                    )
                for name in required:
                    index = columns[name]
                    if index >= len(row):
                        raise ValueError(f"CSV line {line}, column {index + 1} ({name!r}): missing field.")
                index = columns["population"]
                count = row[index].strip()
                if re.fullmatch(r"[0-9]{1,7}|[0-9]{1,3}(?:,[0-9]{3}){1,2}", count):
                    population = int(count.replace(",", ""))
                    if population > 0:
                        lines.append(line)
                        yield Stratum(row[columns["stratum"]].strip(), population, 0)
                        continue
                raise ValueError(
                    f"CSV line {line}, column {index + 1} ('population'): "
                    "expected a positive integer, optionally with comma thousands separators."
                )

        return _validated_strata(strata(), locate_errors=True)
    except _StrataValidationError as error:
        if error.index is None:
            raise ValueError(
                f"{path}: CSV line {header_line + 1}, column 'stratum': expected at least one data row."
            ) from None
        detail = str(error)
        if error.previous_index is not None:
            detail += f" (first appeared on line {lines[error.previous_index]})"
        raise ValueError(f"{path}: CSV line {lines[error.index]}: {detail}.") from None
    except csv.Error as error:
        raise ValueError(f"{path}: invalid CSV at line {reader.line_num}: {error}.") from None
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None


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


def certificate_text(result: AuditResult) -> str:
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
        raise ValueError("Certificate fields do not match schema version 1.")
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


def read_certificate(path: Path, *, expected_sha256: Optional[str] = None) -> AuditResult:
    """Independently check an audit certificate and, if set, its expected digest."""
    content = _read_bytes(path, _CERTIFICATE_BYTES)
    if expected_sha256 is not None:
        if not _is_sha256(expected_sha256):
            raise ValueError("Expected certificate SHA-256 must use 64 lowercase hexadecimal characters.")
        if sha256(content).hexdigest() != expected_sha256:
            raise ValueError("Certificate SHA-256 does not match the expected digest.")
    try:
        payload = json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Invalid certificate JSON.") from error
    record = _record(payload, "schema_version", "alpha", "strata", "upper", "first_excluded")
    version = record["schema_version"]
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported certificate schema version.")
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
    return result
