import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from lotbound import Stratum, audit, handoff
from lotbound.exchange import certificate_text, read_certificate


def sample_certificate():
    return audit([Stratum("First", 12, 5), Stratum("Second", 25, 9)])


def test_decision_binds_exact_certificate_bytes(tmp_path):
    result = sample_certificate()
    plain = certificate_text(result)
    text = "\ufeff" + plain.replace("\n", "\r\n")
    content = text.encode("utf-8")
    certificate = tmp_path / "audit.json"
    certificate.write_bytes(content)
    decision = tmp_path / "decision.json"
    decision.write_text(handoff.decision_text(text, 4), encoding="utf-8")

    record = handoff.read_decision_file(decision)
    assert json.loads(decision.read_bytes()) == {
        "schema_version": 1,
        "tolerance_count": 4,
        "certificate_sha256": hashlib.sha256(content).hexdigest(),
    }
    assert record.tolerance_count == 4
    assert record.certificate_sha256 == hashlib.sha256(content).hexdigest()
    assert read_certificate(certificate, expected_sha256=record.certificate_sha256) == result

    certificate.write_bytes(plain.encode("utf-8"))
    with pytest.raises(ValueError, match="SHA-256.*does not match"):
        read_certificate(certificate, expected_sha256=record.certificate_sha256)
    assert read_certificate(certificate) == result


def test_digest_verification_uses_the_single_parsed_read(tmp_path, monkeypatch):
    result = sample_certificate()
    content = certificate_text(result).encode("utf-8")
    certificate = tmp_path / "audit.json"
    certificate.write_bytes(content)
    original_open = type(certificate).open
    opened = 0

    def open_once(path, *args, **kwargs):
        nonlocal opened
        if path == certificate:
            opened += 1
            assert opened == 1
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(type(certificate), "open", open_once)
    assert read_certificate(certificate, expected_sha256=hashlib.sha256(content).hexdigest()) == result
    assert opened == 1


def test_expected_certificate_digest_uses_lowercase_sha256(tmp_path):
    path = tmp_path / "audit.json"
    path.write_text(certificate_text(sample_certificate()), encoding="utf-8")
    with pytest.raises(ValueError, match="lowercase hexadecimal"):
        read_certificate(path, expected_sha256="A" * 64)


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": True}, {"schema_version": 2}, {"tolerance_count": False},
        {"tolerance_count": -1}, {"tolerance_count": 1.0}, {"tolerance_count": 1_000_001},
        {"certificate_sha256": "not a digest"}, {"certificate_sha256": "A" * 64},
        {"additional": "field"},
    ],
)
def test_decision_rejects_invalid_fields(tmp_path, changes):
    path = tmp_path / "decision.json"
    payload = json.loads(handoff.decision_text("certificate", 0))
    path.write_text(json.dumps({**payload, **changes}), encoding="utf-8")
    with pytest.raises(ValueError, match="[Dd]ecision record"):
        handoff.read_decision_file(path)


def test_decision_rejects_duplicate_json_keys(tmp_path):
    path = tmp_path / "decision.json"
    text = handoff.decision_text("certificate", 0)
    path.write_text(text.replace("{", '{"tolerance_count": 5,', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        handoff.read_decision_file(path)


def test_decision_reader_is_bounded_and_bom_tolerant(tmp_path):
    path = tmp_path / "decision.json"
    data = handoff.decision_text("certificate", 1_000_000).encode("utf-8-sig")
    data += b" " * (4096 - len(data))
    path.write_bytes(data)
    assert handoff.read_decision_file(path).tolerance_count == 1_000_000
    path.write_bytes(data + b" ")
    with pytest.raises(ValueError, match="4,096-byte limit"):
        handoff.read_decision_file(path)


def test_publish_prepares_all_files_before_one_sibling_rename(tmp_path, monkeypatch):
    destination = tmp_path / "parent" / "published"
    outputs = {"certificate.json": "{}\n", "report.html": "<p>Display</p>\n", "decision.json": "{}\n"}
    rename = handoff.os.rename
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

    monkeypatch.setattr(handoff.os, "rename", inspect_rename)
    handoff.publish_audit_directory(
        destination, outputs["certificate.json"], outputs["report.html"], outputs["decision.json"]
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


def test_publish_cleans_staging_when_file_write_fails(tmp_path):
    destination = tmp_path / "published"
    with pytest.raises(UnicodeEncodeError):
        handoff.publish_audit_directory(destination, "{}", "\ud800")
    assert not list(tmp_path.iterdir())


def test_publish_cleans_staging_when_rename_fails(tmp_path, monkeypatch):
    def blocked_rename(source, target):
        raise PermissionError("Synthetic rename failure")

    monkeypatch.setattr(handoff.os, "rename", blocked_rename)
    with pytest.raises(PermissionError, match="Synthetic rename failure"):
        handoff.publish_audit_directory(tmp_path / "published", "{}", "<p>Report</p>")
    assert not list(tmp_path.iterdir())


def test_two_publishers_never_replace_the_winning_directory(tmp_path, monkeypatch):
    destination = tmp_path / "published"
    ready = Barrier(2)
    rename = handoff.os.rename

    def synchronized_rename(source, target):
        ready.wait(timeout=10)
        rename(source, target)

    def publish(marker):
        try:
            handoff.publish_audit_directory(destination, marker, marker)
        except OSError:
            return False
        return True

    monkeypatch.setattr(handoff.os, "rename", synchronized_rename)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(publish, ("First", "Second")))
    assert outcomes.count(True) == 1
    marker = ("First", "Second")[outcomes.index(True)]
    assert {file.name: file.read_text(encoding="utf-8") for file in destination.iterdir()} == {
        "certificate.json": marker, "report.html": marker,
    }
    assert set(tmp_path.iterdir()) == {destination}
