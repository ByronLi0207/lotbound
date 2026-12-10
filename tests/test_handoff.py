import errno
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest

from lotbound import handoff


def test_publish_prepares_all_files_before_one_sibling_rename(tmp_path, monkeypatch):
    destination = tmp_path / "parent" / "published"
    outputs = {"certificate.json": "{}\n", "report.html": "<p>Display</p>\n"}
    rename = handoff._rename_new_directory
    calls = []

    def inspect_rename(source, target):
        calls.append(target)
        assert source.parent == destination.parent
        assert target == destination
        assert not destination.exists()
        assert {file.name: file.read_bytes() for file in source.iterdir()} == {
            name: text.encode("utf-8") for name, text in outputs.items()
        }
        rename(source, target)

    monkeypatch.setattr(handoff, "_rename_new_directory", inspect_rename)
    handoff.publish_audit_directory(
        destination, outputs["certificate.json"], outputs["report.html"]
    )
    assert calls == [destination]
    assert set(destination.parent.iterdir()) == {destination}


@pytest.mark.parametrize("kind", ["file", "empty directory", "populated directory", "broken link"])
def test_publish_refuses_existing_entries(tmp_path, kind):
    destination = tmp_path / "published"
    if kind == "file":
        destination.write_bytes(b"original")
    elif kind == "broken link":
        try:
            destination.symlink_to(tmp_path / "missing", target_is_directory=True)
        except OSError as error:
            pytest.skip(f"Cannot create a symbolic link: {error}")
    else:
        destination.mkdir()
        if kind == "populated directory":
            (destination / "certificate.json").write_bytes(b"original")

    with pytest.raises(FileExistsError, match="already exists"):
        handoff.publish_audit_directory(destination, "new certificate", "new report")
    assert set(tmp_path.iterdir()) == {destination}
    if kind == "file":
        assert destination.read_bytes() == b"original"
    elif kind == "broken link":
        assert destination.is_symlink()
    elif kind == "empty directory":
        assert not list(destination.iterdir())
    else:
        assert (destination / "certificate.json").read_bytes() == b"original"


def test_publish_preserves_empty_destination_created_immediately_before_rename(tmp_path, monkeypatch):
    destination = tmp_path / "published"
    rename = handoff._rename_new_directory

    def create_destination(source, target):
        target.mkdir()
        rename(source, target)

    monkeypatch.setattr(handoff, "_rename_new_directory", create_destination)
    with pytest.raises(FileExistsError) as error:
        handoff.publish_audit_directory(destination, "{}", "<p>Report</p>")
    assert error.value.errno == errno.EEXIST
    assert str(destination) in {str(error.value.filename), str(error.value.filename2)}
    assert destination.is_dir()
    assert not list(destination.iterdir())
    assert set(tmp_path.iterdir()) == {destination}


def test_publish_cleans_staging_when_file_write_fails(tmp_path):
    destination = tmp_path / "published"
    with pytest.raises(UnicodeEncodeError):
        handoff.publish_audit_directory(destination, "{}", "\ud800")
    assert not list(tmp_path.iterdir())


def test_publish_cleans_staging_when_rename_fails(tmp_path, monkeypatch):
    def blocked_rename(source, target):
        raise PermissionError("Synthetic rename failure")

    monkeypatch.setattr(handoff, "_rename_new_directory", blocked_rename)
    with pytest.raises(PermissionError, match="Synthetic rename failure"):
        handoff.publish_audit_directory(tmp_path / "published", "{}", "<p>Report</p>")
    assert not list(tmp_path.iterdir())


def test_two_publishers_never_replace_the_winning_directory(tmp_path, monkeypatch):
    destination = tmp_path / "published"
    ready = Barrier(2)
    rename = handoff._rename_new_directory

    def synchronized_rename(source, target):
        ready.wait(timeout=10)
        rename(source, target)

    def publish(marker):
        try:
            handoff.publish_audit_directory(destination, marker, marker)
        except OSError:
            return False
        return True

    monkeypatch.setattr(handoff, "_rename_new_directory", synchronized_rename)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(publish, ("First", "Second")))
    assert outcomes.count(True) == 1
    marker = ("First", "Second")[outcomes.index(True)]
    assert {file.name: file.read_text(encoding="utf-8") for file in destination.iterdir()} == {
        "certificate.json": marker, "report.html": marker,
    }
    assert set(tmp_path.iterdir()) == {destination}


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="Native POSIX symbol lookup")
def test_publish_reports_a_missing_exclusive_rename_without_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff.ctypes, "CDLL", lambda *args, **kwargs: SimpleNamespace())

    def plain_rename(*args):
        pytest.fail("Called a rename that can replace an empty directory")

    monkeypatch.setattr(handoff.os, "rename", plain_rename)
    destination = tmp_path / "published"
    with pytest.raises(OSError, match="Atomic no-replace.*could not be loaded") as error:
        handoff.publish_audit_directory(destination, "{}", "<p>Report</p>")
    assert error.value.errno == errno.ENOSYS
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="Native POSIX errno")
@pytest.mark.parametrize("code", [errno.ENOTSUP, errno.EACCES])
def test_publish_preserves_native_errno_and_does_not_retry(tmp_path, monkeypatch, code):
    calls = []

    def fail_exclusive_rename(*args):
        calls.append(args)
        handoff.ctypes.set_errno(code)
        return -1

    library = SimpleNamespace(renameat2=fail_exclusive_rename, renamex_np=fail_exclusive_rename)
    monkeypatch.setattr(handoff.ctypes, "CDLL", lambda *args, **kwargs: library)
    destination = tmp_path / "published"
    with pytest.raises(OSError) as error:
        handoff.publish_audit_directory(destination, "{}", "<p>Report</p>")
    assert error.value.errno == code
    assert error.value.filename == str(destination)
    if code == errno.ENOTSUP:
        assert "Atomic no-replace" in str(error.value)
    assert len(calls) == 1
    assert not list(tmp_path.iterdir())
