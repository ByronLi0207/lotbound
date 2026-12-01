import io
import os
import struct
import subprocess
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path

import pytest


SCANNER = Path(__file__).resolve().parents[1] / "scripts" / "scan_release.py"


def credential():
    return "gh" + "p_" + "Z" * 36


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.delenv("LOTBOUND_PRIVATE_TERMS", raising=False)
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Release Bot")
    git(tmp_path, "config", "user.email", "noreply" + "@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    hooks = Path(".git", "test-hooks")
    (tmp_path / hooks).mkdir()
    git(tmp_path, "config", "core.hooksPath", hooks.as_posix())
    return tmp_path


def scan(root, *args):
    return subprocess.run(
        [sys.executable, str(SCANNER), *map(str, args)],
        cwd=root, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True,
    )


def stage(repo, name, contents):
    path = repo / name
    path.write_bytes(contents)
    git(repo, "add", "--", name)
    return path


def commit(repo, message="Snapshot"):
    git(repo, "commit", "-q", "-m", message)


def counts(result, category):
    prefix = category + ": "
    return int(next(line.removeprefix(prefix) for line in result.stdout.splitlines() if line.startswith(prefix)))


def test_scans_index_when_worktree_content_differs_or_disappears(repo):
    path = stage(repo, "sample.txt", credential().encode())
    path.write_text("Clean worktree", encoding="utf-8")
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == 1
    assert credential() not in (result.stdout + result.stderr)

    path.unlink()
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == 1


def test_ignores_unstaged_content_and_retains_metadata_placeholder(repo):
    path = stage(repo, "sample.txt", b"Clean staged content")
    commit(repo)
    path.write_text(credential(), encoding="utf-8")
    result = scan(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert counts(result, "Email matches") == 0


def test_scans_deleted_blobs_and_names_on_other_refs(repo, monkeypatch):
    stage(repo, "current.txt", b"Current content")
    commit(repo)
    current = git(repo, "branch", "--show-current")
    git(repo, "checkout", "-q", "-b", "archived")
    secret_name = "Historical" + "Marker"
    stage(repo, secret_name + ".txt", credential().encode())
    commit(repo)
    git(repo, "rm", "-q", "--", secret_name + ".txt")
    commit(repo)
    git(repo, "checkout", "-q", current)
    monkeypatch.setenv("LOTBOUND_PRIVATE_TERMS", secret_name)

    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == 1
    assert counts(result, "Private term matches") == 1
    assert secret_name not in (result.stdout + result.stderr)
    assert credential() not in (result.stdout + result.stderr)


def test_counts_a_blob_once_across_aliases_history_and_index(repo):
    stage(repo, "first.txt", credential().encode())
    commit(repo)
    stage(repo, "second.txt", credential().encode())
    commit(repo)
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == 1


def test_scans_commit_messages_and_real_identity_fields(repo):
    stage(repo, "sample.txt", b"Contents")
    email = "placeholder" + "@local.test"
    git(repo, "config", "user.email", email)
    commit(repo, "Synthetic reference " + credential())
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Email matches") == 2
    assert counts(result, "Credential matches") == 1
    assert email not in (result.stdout + result.stderr)
    assert credential() not in (result.stdout + result.stderr)


@pytest.mark.parametrize(("namespace", "packed"), [("heads", False), ("tags", True)])
def test_scans_ref_names_without_disclosing_them(repo, monkeypatch, namespace, packed):
    stage(repo, "sample.txt", b"Clean contents")
    commit(repo)
    private_name = "Private" + "RefProbe"
    monkeypatch.setenv("LOTBOUND_PRIVATE_TERMS", private_name)
    names = {
        "CJK characters": "release-" + chr(0x4E2D),
        "Email matches": "reference" + "@local.test",
        "Local path matches": "/".join(("scratch", "Users", "SyntheticAccount", "source")),
        "Private term matches": private_name,
        "Credential matches": credential(),
    }
    for name in names.values():
        git(repo, "update-ref", f"refs/{namespace}/{name}", "HEAD")
    if packed:
        git(repo, "pack-refs", "--all")

    result = scan(repo)
    assert result.returncode == 1
    output = result.stdout + result.stderr
    for category, name in names.items():
        assert counts(result, category) == 1
        assert name not in output
        assert f"refs/{namespace}/{name}" not in output


@pytest.mark.parametrize("separator", ["/", "\\"])
@pytest.mark.parametrize("directory", ["Users", "users"])
def test_scans_windows_home_paths_using_either_separator(repo, separator, directory):
    private_path = separator.join(("C:", directory, "SyntheticAccount", "item.txt"))
    stage(repo, "sample.txt", private_path.encode())
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Local path matches") == 1
    assert private_path not in (result.stdout + result.stderr)


def test_scans_machine_paths_outside_home_without_disclosing_them(repo):
    paths = (
        "/".join(("", "private", "var", "folders", "HostCache", "result.json")),
        "/".join(("", "Volumes", "LocalMount", "analysis.csv")),
        "/".join(("", "tmp", "LocalRun", "settings.json")),
        "\\".join(("D:", "Projects", "LocalWorkspace", "manifest.json")),
        "\\".join(("", "", "LocalMachine", "SharedData", "result.json")),
    )
    stage(repo, "sample.txt", "\n".join(paths).encode())
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Local path matches") == len(paths)
    assert all(path not in result.stdout + result.stderr for path in paths)


def test_scans_common_credential_assignments_and_deduplicates_signatures(repo):
    plain = "V8" + "k" * 14
    quoted = "Mix" + "-12" * 4
    password = "plain" + "Secret87!"
    values = (plain, quoted, password, credential())
    secret_field = "client_secret"
    password_field = "password"
    settings = (
        f"export API_KEY={plain}",
        f'"{secret_field}": "{quoted}",',
        f"service({password_field}='{password}')",
        f"GITHUB_TOKEN={credential()}",
    )
    stage(repo, "sample.txt", "\n".join(settings).encode())
    result = scan(repo)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == len(values)
    assert all(value not in result.stdout + result.stderr for value in values)


def test_web_paths_placeholders_and_code_references_do_not_match(repo):
    urls = [
        "/".join(("https:", "", "example.invalid", "Users", "docs", "intro")),
        "/".join(("https:", "", "example.invalid", "tmp", "docs", "intro")),
    ]
    settings = [
        'API_KEY="your_api_key_here"',
        "GITHUB_TOKEN=${GITHUB_TOKEN}",
        "PASSWORD=example-password",
        "access_token: 'replace_me'",
        "CLIENT_SECRET=" + '"{client_secret}"',
        "token = configured_token",
    ]
    stage(repo, "sample.txt", "\n".join(urls + settings).encode())
    result = scan(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert counts(result, "Local path matches") == 0
    assert counts(result, "Credential matches") == 0


def test_shallow_clone_cannot_pass_full_history_scan(repo, tmp_path_factory):
    stage(repo, "sample.txt", b"Contents")
    commit(repo)
    stage(repo, "sample.txt", b"Revised contents")
    commit(repo)
    shallow = tmp_path_factory.mktemp("shallow")
    git(shallow, "clone", "-q", "--depth", "1", repo.as_uri(), ".")
    result = scan(shallow)
    assert result.returncode != 0
    assert "shallow" in (result.stdout + result.stderr).lower()


def png_with_metadata():
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"tEXt", b"Keyword\0Metadata")
        + chunk(b"IEND", b"")
    )


def write_sdist(path, names_and_contents, **metadata):
    with tarfile.open(path, "w:gz") as archive:
        for name, contents in names_and_contents:
            member = tarfile.TarInfo(name)
            member.size = len(contents)
            member.uname = member.gname = "root"
            for key, value in metadata.items():
                setattr(member, key, value)
            archive.addfile(member, io.BytesIO(contents))


def test_scans_real_wheel_and_sdist_members_and_reports_only_counts(tmp_path):
    wheel = tmp_path / "dummy-0.1.0-py3-none-any.whl"
    sdist = tmp_path / "dummy-0.1.0.tar.gz"
    aws_key = "AK" + "IA" + "Q" * 16
    private_key = "-----BEGIN " + "OPENSSH " + "PRIVATE KEY-----"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("dummy/__init__.py", aws_key)
        archive.writestr("dummy/" + credential() + ".txt", "Content")
    write_sdist(sdist, [("dummy-0.1.0/README.md", private_key.encode())])

    result = scan(tmp_path, "--archives", wheel, sdist)
    assert result.returncode == 1
    assert counts(result, "Credential matches") == 3
    for value in (aws_key, private_key, credential()):
        assert value not in (result.stdout + result.stderr)


def test_clean_archives_pass_and_png_metadata_is_rejected(tmp_path):
    wheel = tmp_path / "dummy-0.1.0-py3-none-any.whl"
    sdist = tmp_path / "dummy-0.1.0.tar.gz"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("dummy/__init__.py", "Clean")
    write_sdist(sdist, [("dummy-0.1.0/README.md", b"Clean")])
    result = scan(tmp_path, "--archives", wheel, sdist)
    assert result.returncode == 0, result.stdout + result.stderr

    write_sdist(sdist, [("dummy-0.1.0/image.png", png_with_metadata())])
    result = scan(tmp_path, "--archives", wheel, sdist)
    assert result.returncode == 1
    assert counts(result, "Binary policy violations") == 1


def test_sdist_owner_metadata_is_scanned(tmp_path, monkeypatch):
    sdist = tmp_path / "dummy-0.1.0.tar.gz"
    private_owner = "Local" + "AccountMarker"
    write_sdist(sdist, [("dummy-0.1.0/README.md", b"Clean")], uname=private_owner)
    monkeypatch.setenv("LOTBOUND_PRIVATE_TERMS", private_owner)
    result = scan(tmp_path, "--archives", sdist)
    assert result.returncode == 1
    assert counts(result, "Private term matches") == 1
    assert private_owner not in (result.stdout + result.stderr)


@pytest.mark.parametrize(
    "metadata",
    [
        {"uid": 501}, {"gid": 20}, {"uname": ""}, {"gname": "wheel"},
        {"uid": 501, "pax_headers": {"uid": "0"}},
        {"pax_headers": {"gname": "root"}},
    ],
)
def test_sdist_rejects_nonneutral_ids_names_and_pax_overrides(tmp_path, metadata):
    sdist = tmp_path / "dummy-0.1.0.tar.gz"
    write_sdist(sdist, [("dummy-0.1.0/README.md", b"Clean")], **metadata)
    result = scan(tmp_path, "--archives", sdist)
    assert result.returncode == 1
    assert counts(result, "Binary policy violations") == 1


def test_wheel_rejects_data_in_directory_member(tmp_path):
    wheel = tmp_path / "dummy-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("dummy/", credential())
    result = scan(tmp_path, "--archives", wheel)
    assert result.returncode == 1
    assert counts(result, "Binary policy violations") == 1


@pytest.mark.parametrize("extension", ["whl", "tar.gz"])
def test_archive_rejects_expansion_over_member_limit(tmp_path, extension):
    path = tmp_path / f"dummy-0.1.0.{extension}"
    contents = b"x" * (16 * 1024 * 1024 + 1)
    if extension == "whl":
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("dummy/__init__.py", contents)
    else:
        write_sdist(path, [("dummy-0.1.0/README.md", contents)])
    result = scan(tmp_path, "--archives", path)
    assert result.returncode == 1
    assert counts(result, "Binary policy violations") == 1
