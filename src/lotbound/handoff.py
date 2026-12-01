"""Bind an audit decision to a certificate and publish a complete audit bundle."""

import ctypes
import errno
import json
import os
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from .core import MAX_POPULATION
from .exchange import _is_sha256, _read_text


_DECISION_BYTES = 4 * 1024
_DECISION_FIELDS = {"schema_version", "tolerance_count", "certificate_sha256"}
_LINUX_AT_FDCWD = -100
_LINUX_RENAME_NOREPLACE = 1
_MACOS_RENAME_EXCL = 0x00000004
_NO_REPLACE_UNAVAILABLE = "Atomic no-replace audit directory publication is unavailable"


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
    raise FileExistsError(errno.EEXIST, "Audit output directory already exists", os.fspath(destination))


def _rename_new_directory(source: Path, destination: Path) -> None:
    if os.name == "nt":
        os.rename(source, destination)  # Windows rename fails when the target exists.
        return

    destination_name = os.fspath(destination)
    source_bytes, destination_bytes = os.fsencode(source), os.fsencode(destination_name)
    if sys.platform == "linux":
        symbol = "renameat2"
        argument_types = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        arguments = (
            _LINUX_AT_FDCWD, source_bytes, _LINUX_AT_FDCWD, destination_bytes, _LINUX_RENAME_NOREPLACE,
        )
    elif sys.platform == "darwin":
        symbol = "renamex_np"
        argument_types = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        arguments = (source_bytes, destination_bytes, _MACOS_RENAME_EXCL)
    else:
        raise OSError(errno.ENOTSUP, f"{_NO_REPLACE_UNAVAILABLE} on this platform", destination_name)

    try:
        rename = getattr(ctypes.CDLL(None, use_errno=True), symbol)
    except (AttributeError, OSError) as error:
        code = getattr(error, "errno", None) or errno.ENOSYS
        raise OSError(code, f"{_NO_REPLACE_UNAVAILABLE} because {symbol} could not be loaded", destination_name) from error
    rename.argtypes = argument_types
    rename.restype = ctypes.c_int
    if rename(*arguments) == 0:
        return

    code = ctypes.get_errno()
    if code == errno.EEXIST:
        raise FileExistsError(code, "Audit output directory already exists", destination_name)
    if code in {errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP} or (
        sys.platform == "linux" and code == errno.EINVAL
    ):
        raise OSError(code, f"{_NO_REPLACE_UNAVAILABLE} on this system or filesystem", destination_name)
    raise OSError(code, os.strerror(code), destination_name)


def publish_audit_directory(
    destination: Path, certificate: str, report: str, decision: Optional[str] = None
) -> None:
    """Publish a complete audit bundle with one exclusive sibling directory rename."""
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

        # The native rename also guards against an entry appearing after this check.
        _require_new_destination(destination)
        _rename_new_directory(staged, destination)
