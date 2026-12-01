"""Bind an audit decision to a certificate and publish a complete audit bundle."""

import json
import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from .core import MAX_POPULATION
from .exchange import _is_sha256, _read_text


_DECISION_BYTES = 4 * 1024
_DECISION_FIELDS = {"schema_version", "tolerance_count", "certificate_sha256"}


@dataclass(frozen=True)
class DecisionRecord:
    """A preset tolerance and SHA-256 digest of its audit certificate."""

    tolerance_count: int
    certificate_sha256: str


def _check_tolerance_count(value: int) -> None:
    if type(value) is not int or not 0 <= value <= MAX_POPULATION:
        raise ValueError(f"Decision record tolerance count must be an integer from 0 to {MAX_POPULATION:,}.")


def decision_text(certificate: str, tolerance_count: int) -> str:
    """Serialize a decision record bound to the certificate's exact UTF-8 bytes."""
    _check_tolerance_count(tolerance_count)
    record = {
        "schema_version": 1,
        "tolerance_count": tolerance_count,
        "certificate_sha256": sha256(certificate.encode("utf-8")).hexdigest(),
    }
    return json.dumps(record, indent=2) + "\n"


def _decision_fields(pairs: list) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Decision record has a duplicate JSON key.")
    return fields


def read_decision_file(path: Path) -> DecisionRecord:
    """Read a bounded version 1 decision record."""
    try:
        record = json.loads(_read_text(path, _DECISION_BYTES), object_pairs_hook=_decision_fields)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Invalid decision record JSON.") from error
    if not isinstance(record, dict) or record.keys() != _DECISION_FIELDS:
        raise ValueError("Decision record fields do not match schema version 1.")
    if type(record["schema_version"]) is not int or record["schema_version"] != 1:
        raise ValueError("Unsupported decision record schema version.")
    tolerance_count = record["tolerance_count"]
    _check_tolerance_count(tolerance_count)
    digest = record["certificate_sha256"]
    if not _is_sha256(digest):
        raise ValueError("Decision record certificate SHA-256 must use 64 lowercase hexadecimal characters.")
    return DecisionRecord(tolerance_count, digest)


def _require_new_destination(destination: Path) -> None:
    try:
        destination.lstat()
    except FileNotFoundError:
        return
    raise FileExistsError(f"Audit output directory already exists: {destination}")


def publish_audit_directory(
    destination: Path, certificate: str, report: str, decision: Optional[str] = None
) -> None:
    """Write a complete bundle before publishing it with one sibling directory rename."""
    files = {"certificate.json": certificate, "report.html": report}
    if decision is not None:
        files["decision.json"] = decision

    _require_new_destination(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".lotbound-audit-", dir=destination.parent) as temporary:
        staged = Path(temporary)
        for name, text in files.items():
            with (staged / name).open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)

        # POSIX rename refuses to replace a populated directory. The recheck
        # also rejects an empty entry created while the files were staged.
        _require_new_destination(destination)
        os.rename(staged, destination)
