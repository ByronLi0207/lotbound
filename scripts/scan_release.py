"""Scan Git index and history or built release archives for policy violations."""

import argparse
import gzip
import os
import re
import stat
import struct
import subprocess
import sys
import tarfile
import zipfile
import zlib
from collections import defaultdict
from pathlib import Path, PurePosixPath


CJK = re.compile(
    r"[\u1100-\u11ff\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3100-\u312f"
    r"\u3130-\u318f\u31a0-\u31bf\u31c0-\u31ef\u31f0-\u31ff\u3200-\u33ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff"
    r"\ufe30-\ufe4f\uff65-\uff9f\U0001b000-\U0001b2ff\U00020000-\U000323af]"
)
WEB_URL = re.compile(r"\b(?:https?|ftp)://[^\s\"'<>`]+", re.IGNORECASE)
LOCAL_PATH = re.compile(
    r"\b[A-Za-z]:[\\/](?=[^\\/\s\"'<>])"
    r"|(?i:(?<![\w\\])\\\\[A-Z0-9][A-Z0-9.-]*\\[A-Z0-9][A-Z0-9._$-]*\\)"
    r"|/" r"(?:Users|home)/"
    r"|(?<![\w.])/" r"(?:private/(?:var/folders|tmp)|var/(?:folders|tmp)|tmp|Volumes|mnt|media)/"
)
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", re.ASCII)
PLACEHOLDER_EMAIL = "noreply" + "@example.com"
PUBLISHED_EMAIL = "236154802+ByronLi0207" + "@" + "users.noreply.github.com"
CREDENTIALS = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    r"|\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255})\b"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\bAIza[A-Za-z0-9_-]{35}\b"
    r"|\b(?:xox[baprs]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,})\b"
    r"|\b(?:sk-[A-Za-z0-9_-]{20,}|[sr]k_live_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{30,})\b"
    r"|\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@[^\s/@]+"
)
CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?<![\w-])[\"']?(?P<name>(?:[a-z0-9]+[_-])*"
    r"(?:api[_-]?key|access[_-]?key|private[_-]?key|token|secret|password|passwd))"
    r"[\"']?[ \t]*(?P<operator>[:=])[ \t]*"
    r"(?P<value>\"[^\"\s]{8,512}\"|'[^'\s]{8,512}'|[a-z0-9_.~+/@%*^&!$=?-]{8,512})"
    r"(?=$|[\s,;}\])])",
    re.IGNORECASE | re.ASCII,
)
CREDENTIAL_PLACEHOLDER = re.compile(
    r"(?:password|secret|token|api[_-]?key|redacted|changeme|"
    r"(?:your|example|sample|dummy|placeholder|replace|insert|redacted|change)[_-][a-z0-9_-]+|"
    r"\{[a-z_][a-z0-9_]*\}|\{\{[a-z_][a-z0-9_]*\}\})",
    re.IGNORECASE,
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_CHUNKS = {b"IHDR", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"pHYs", b"PLTE", b"tRNS"}
GIT = ["git", "--no-replace-objects"]
GIT_FILE_MODES = {b"100644", b"100755"}
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_MEMBER_BYTES = 16 * 1024 * 1024
MAX_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 1024
TAR_OWNER_FIELDS = {"uid", "gid", "uname", "gname"}
BINARY = "Binary policy violations"
CATEGORIES = (
    "CJK characters", "Local path matches", "Email matches", "Private term matches",
    "Credential matches", BINARY,
)


class ScanError(Exception):
    """A policy scan could not be completed for an input."""


def clean_png(data: bytes) -> bool:
    """Accept pixel and color chunks only, so binary files cannot carry text metadata."""
    if not data.startswith(PNG_SIGNATURE):
        return False
    offset = len(PNG_SIGNATURE)
    while len(data) - offset >= 12:
        length, name = struct.unpack_from(">I4s", data, offset)
        offset += 12 + length
        if name not in PNG_CHUNKS or offset > len(data):
            return False
        if name == b"IEND":
            return length == 0 and offset == len(data)
    return False


def credential_assignments(text: str) -> int:
    count = 0
    for match in CREDENTIAL_ASSIGNMENT.finditer(text):
        raw = match["value"]
        quoted = raw[0] in "\"'"
        value = raw[1:-1] if quoted else raw
        if (
            value.startswith(("$", "<")) or len(set(value)) == 1
            or CREDENTIAL_PLACEHOLDER.fullmatch(value)
        ):
            continue
        if (
            not quoted and match["operator"] == "=" and not match["name"].isupper()
            and "_" in value and value.isidentifier() and value.islower()
        ):
            continue  # A lower-case code assignment can refer to a variable.
        if not CREDENTIALS.search(value):
            count += 1  # A known signature in the value is already counted.
    return count


class Scanner:
    def __init__(self) -> None:
        self.counts = dict.fromkeys(CATEGORIES, 0)
        self.private_terms = [
            re.compile(re.escape(term.strip()), re.IGNORECASE)
            for term in os.environ.get("LOTBOUND_PRIVATE_TERMS", "").splitlines()
            if term.strip()
        ]

    def record(self, label: str, category: str, count: int = 1) -> None:
        if count:
            self.counts[category] += count
            print(f"{label}: {category}: {count}")

    def text(self, label: str, text: str, *, identity_email: bool = False) -> None:
        self.record(label, "CJK characters", sum(1 for _ in CJK.finditer(text)))
        self.record(label, "Local path matches", len(LOCAL_PATH.findall(WEB_URL.sub(" ", text))))
        self.record(label, "Email matches", 1 if identity_email else len(EMAIL.findall(text)))
        self.record(label, "Private term matches", sum(len(term.findall(text)) for term in self.private_terms))
        self.record(label, "Credential matches", len(CREDENTIALS.findall(text)) + credential_assignments(text))

    def data(self, label: str, data: bytes) -> str:
        if data.startswith(PNG_SIGNATURE):
            return "png" if clean_png(data) else "invalid"
        if b"\0" in data:
            return "invalid"
        try:
            self.text(label, data.decode("utf-8"))
        except UnicodeDecodeError:
            return "invalid"
        return "text"

    def object_metadata(self, label: str, data: bytes) -> None:
        header, sep, body = data.partition(b"\n\n")
        lines = []
        for line in header.split(b"\n"):
            if line.startswith((b"author ", b"committer ", b"tagger ")):
                name, start, tail = line.rpartition(b" <")
                email, end, timestamp = tail.partition(b"> ")
                if start and end:
                    if email not in (PLACEHOLDER_EMAIL.encode("ascii"), PUBLISHED_EMAIL.encode("ascii")):
                        self.text(label, email.decode("utf-8", "replace"), identity_email=True)
                    line = name + b" " + timestamp
            lines.append(line)
        if self.data(label, b"\n".join(lines) + sep + body) != "text":
            self.record(label, BINARY)


def git(*args: str) -> bytes:
    return subprocess.check_output(GIT + list(args), stderr=subprocess.DEVNULL)


def read_object(process, oid: bytes) -> tuple[bytes, bytes]:
    process.stdin.write(oid + b"\n")
    process.stdin.flush()
    fields = process.stdout.readline().split()
    if len(fields) != 3 or fields[0] != oid:
        raise ScanError("A reachable Git object could not be read.")
    size = int(fields[2])
    data = process.stdout.read(size)
    if len(data) != size or process.stdout.read(1) != b"\n":
        raise ScanError("A reachable Git object is incomplete.")
    return fields[1], data


def tree_entries(data: bytes, oid_size: int):
    offset = 0
    while offset < len(data):
        separator = data.index(b"\0", offset)
        mode, name = data[offset:separator].split(b" ", 1)
        offset = separator + 1 + oid_size
        child = data[separator + 1:offset].hex().encode("ascii")
        if len(child) != oid_size * 2:
            raise ScanError("A reachable Git tree is incomplete.")
        yield mode, name, child


def scan_git(scanner: Scanner) -> None:
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ScanError("Git checkout is shallow. Fetch the full history before scanning.")

    refs = git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/tags")
    for ref in refs.splitlines():
        scanner.text("Git ref name", ref.decode("utf-8", errors="replace"))

    paths = set()
    tracked = set()
    uses = defaultdict(set)
    violations = set()

    def register(path: bytes, mode: bytes, oid: bytes) -> None:
        if path not in paths:
            paths.add(path)
            try:
                scanner.text("Git path", path.decode("utf-8"))
            except UnicodeDecodeError:
                scanner.record("Git path", BINARY)
        if mode in GIT_FILE_MODES:
            uses[oid].add("png" if path.lower().endswith(b".png") else "text")
        elif mode != b"40000" and (path, mode) not in violations:
            scanner.record("Git path mode", BINARY)
            violations.add((path, mode))

    objects = set(git("rev-list", "--objects", "--no-object-names", "--all").splitlines())
    for entry in filter(None, git("ls-files", "--stage", "--full-name", "-z", ":/").split(b"\0")):
        metadata, path = entry.split(b"\t", 1)
        mode, oid, stage = metadata.split()
        tracked.add(path)
        register(path, mode, oid)
        if stage != b"0":
            scanner.record("Git index conflict", BINARY)
        if mode != b"160000":  # A gitlink points into another repository.
            objects.add(oid)

    trees = {}
    roots = set()
    subtrees = set()
    blobs = {}
    commits = 0
    with subprocess.Popen(
        GIT + ["cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        for oid in sorted(objects):
            kind, data = read_object(process, oid)
            label = f"Git {kind.decode('ascii')} {oid[:12].decode('ascii')}"
            if kind == b"blob":
                blobs[oid] = scanner.data(label, data)
            elif kind == b"tree":
                entries = tuple(tree_entries(data, len(oid) // 2))
                trees[oid] = entries
                subtrees.update(child for mode, _, child in entries if mode == b"40000")
            elif kind in (b"commit", b"tag"):
                scanner.object_metadata(label, data)
                if kind == b"commit":
                    commits += 1
                    roots.add(data.split(b"\n", 1)[0].split(b" ", 1)[1])
        process.stdin.close()
        if process.wait() != 0:
            raise ScanError("Git object read failed.")

    # History can reuse a subtree at the same prefix across many commits.
    # Visit each tree/prefix pair once and scan each blob just once by its ID.
    pending = [(oid, b"") for oid in roots | (trees.keys() - subtrees)]
    visited = set()
    while pending:
        oid, prefix = pending.pop()
        if (oid, prefix) in visited:
            continue
        visited.add((oid, prefix))
        for mode, name, child in trees[oid]:
            path = prefix + name
            register(path, mode, child)
            if mode == b"40000":
                pending.append((child, path + b"/"))

    if uses.keys() - blobs.keys():
        raise ScanError("A Git tree or index entry does not resolve to a blob.")
    for oid, kind in blobs.items():
        if kind == "invalid" or (oid in uses and uses[oid] != {kind}):
            scanner.record(f"Git blob {oid[:12].decode('ascii')}", BINARY)

    print(f"Tracked files: {len(tracked)}")
    print(f"Reachable Git commits: {commits}")
    print(f"Unique Git blobs: {len(blobs)}")


class BoundedReader:
    def __init__(self, stream) -> None:
        self.stream = stream
        self.remaining = MAX_EXPANDED_BYTES

    def read(self, size: int) -> bytes:
        limit = self.remaining + 1
        data = self.stream.read(limit if size < 0 else min(size, limit))
        self.remaining -= len(data)
        if self.remaining < 0:
            raise ScanError("Archive expansion limit exceeded.")
        return data


def scan_member_name(scanner: Scanner, label: str, name: str) -> None:
    scanner.text(label, name)
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name or "\x00" in name:
        raise ScanError("Invalid archive member path.")


def scan_member_data(scanner: Scanner, label: str, name: str, data: bytes, size: int) -> None:
    expected = "png" if name.lower().endswith(".png") else "text"
    if len(data) != size or scanner.data(label, data) != expected:
        scanner.record(label, BINARY)


def scan_wheel(scanner: Scanner, label: str, path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        if scanner.data(label, archive.comment) != "text":
            raise ScanError("Invalid ZIP comment.")
        entries = archive.infolist()
        if len(entries) > MAX_MEMBERS or sum(member.file_size for member in entries) > MAX_EXPANDED_BYTES:
            raise ScanError("Wheel exceeds its member or expansion limit.")
        for index, member in enumerate(entries, 1):
            item = f"{label} member {index}"
            scan_member_name(scanner, item, member.orig_filename)
            if member.file_size > MAX_MEMBER_BYTES or member.extra:
                raise ScanError("Wheel member exceeds its size limit or contains extra metadata.")
            if scanner.data(item, member.comment) != "text":
                raise ScanError("Invalid ZIP member comment.")
            file_type = stat.S_IFMT(member.external_attr >> 16)
            if member.is_dir():
                if member.file_size or file_type not in (0, stat.S_IFDIR):
                    raise ScanError("Invalid ZIP directory member.")
                continue
            if file_type not in (0, stat.S_IFREG):
                raise ScanError("Invalid ZIP member type.")
            with archive.open(member) as stream:
                data = stream.read(member.file_size + 1)
            scan_member_data(scanner, item, member.filename, data, member.file_size)


def scan_sdist(scanner: Scanner, label: str, path: Path) -> None:
    with gzip.open(path, "rb") as stream, tarfile.open(fileobj=BoundedReader(stream), mode="r|") as archive:
        for index, member in enumerate(archive, 1):
            item = f"{label} member {index}"
            if index > MAX_MEMBERS or not 0 <= member.size <= MAX_MEMBER_BYTES:
                raise ScanError("Source archive exceeds its member or size limit.")
            scan_member_name(scanner, item, member.name)
            scanner.text(item, member.uname + "\n" + member.gname)
            if (
                (member.uid, member.gid, member.uname, member.gname) != (0, 0, "root", "root")
                or not TAR_OWNER_FIELDS.isdisjoint(member.pax_headers)
            ):
                scanner.record(item, BINARY)
            for key, value in member.pax_headers.items():
                if key != "path":  # The member name already covers this value.
                    scanner.text(item, key + "\n" + value)
            if member.isdir() and member.size == 0:
                continue
            if not member.isfile() or member.issparse():
                raise ScanError("Invalid tar member type.")
            with archive.extractfile(member) as file:
                data = file.read(member.size + 1)
            scan_member_data(scanner, item, member.name, data, member.size)


def scan_archives(scanner: Scanner, paths: list[Path]) -> None:
    for index, path in enumerate(paths, 1):
        label = f"Archive {index}"
        try:
            scan_member_name(scanner, label, path.name)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARCHIVE_BYTES:
                raise ScanError("Archive is not a regular file within its compressed size limit.")
            if path.name.endswith(".whl"):
                scan_wheel(scanner, label, path)
            elif path.name.endswith(".tar.gz"):
                scan_sdist(scanner, label, path)
            else:
                raise ScanError("Archive must be a wheel or gzip-compressed source archive.")
        except (ScanError, OSError, EOFError, RuntimeError, ValueError, tarfile.TarError, zipfile.BadZipFile, zlib.error):
            scanner.record(label, BINARY)
    print(f"Scanned release archives: {len(paths)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", nargs="+", type=Path, help="scan built wheel and source archives instead of Git")
    args = parser.parse_args()
    scanner = Scanner()
    try:
        if args.archives:
            scan_archives(scanner, args.archives)
        else:
            scan_git(scanner)
    except ScanError as error:
        print(f"Release scan incomplete: {error}", file=sys.stderr)
        return 2
    except (subprocess.SubprocessError, OSError, ValueError, IndexError, KeyError):
        print("Release scan incomplete: Git index or history could not be read.", file=sys.stderr)
        return 2

    for category, count in scanner.counts.items():
        print(f"{category}: {count}")
    return int(any(scanner.counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
