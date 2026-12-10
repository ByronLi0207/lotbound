"""Publish a complete audit bundle without overwriting another inspection."""

import ctypes
import errno
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
_LINUX_AT_FDCWD = -100
_LINUX_RENAME_NOREPLACE = 1
_MACOS_RENAME_EXCL = 0x00000004
_NO_REPLACE_UNAVAILABLE = "Atomic no-replace audit directory publication is unavailable"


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
    destination: Path, certificate: str, report: str, *, summary: Optional[str] = None,
) -> None:
    """Publish a complete audit bundle with one exclusive sibling directory rename."""
    files = {"certificate.json": certificate, "report.html": report}
    if summary is not None:
        files["summary.csv"] = summary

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
