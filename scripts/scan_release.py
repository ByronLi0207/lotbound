"""Scan Git-tracked source, names and history for release-policy violations."""

import os
import re
import struct
import subprocess
from pathlib import Path


CJK = re.compile(
    r"[\u1100-\u11ff\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3100-\u312f"
    r"\u3130-\u318f\u31a0-\u31bf\u31c0-\u31ef\u31f0-\u31ff\u3200-\u33ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff"
    r"\ufe30-\ufe4f\uff65-\uff9f\U0001b000-\U0001b2ff\U00020000-\U000323af]"
)
LOCAL_PATH = re.compile(r"/" + r"(?:Users|home)/|[A-Za-z]:\\Users\\")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", re.ASCII)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_CHUNKS = {b"IHDR", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"pHYs", b"PLTE", b"tRNS"}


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


def main() -> int:
    counts = dict.fromkeys(("CJK characters", "Local path matches", "Email matches",
                            "Private term matches", "Binary policy violations"), 0)
    private_terms = [
        re.compile(re.escape(term.strip()), re.IGNORECASE)
        for term in os.environ.get("LOTBOUND_PRIVATE_TERMS", "").splitlines()
        if term.strip()
    ]
    files = subprocess.check_output(["git", "ls-files", "-z"]).decode("utf-8").split("\0")

    def scan(label: str, text: str) -> None:
        matches = {
            "CJK characters": len(CJK.findall(text)),
            "Local path matches": len(LOCAL_PATH.findall(text)),
            "Email matches": len(EMAIL.findall(text)),
            "Private term matches": sum(len(term.findall(text)) for term in private_terms),
        }
        for category, count in matches.items():
            if count:
                counts[category] += count
                print(f"{label}: {category}: {count}")

    for name in filter(None, files):
        path = Path(name)
        scan("File name", name)
        if path.is_symlink():
            counts["Binary policy violations"] += 1
            print(f"{name}: symlink is outside release policy")
            continue
        data = path.read_bytes()
        if path.suffix.lower() == ".png":
            if not clean_png(data):
                counts["Binary policy violations"] += 1
                print(f"{name}: unsupported PNG metadata or structure")
            continue
        try:
            scan(name, data.decode("utf-8"))
        except UnicodeDecodeError:
            counts["Binary policy violations"] += 1
            print(f"{name}: expected UTF-8 or PNG")

    if subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"],
                      stdout=subprocess.DEVNULL, check=False).returncode == 0:
        history = subprocess.check_output(["git", "log", "--format=%B%n%an%n%cn"], text=True)
        scan("Commit messages and names", history)
        addresses = subprocess.check_output(["git", "log", "--format=%ae%n%ce"], text=True)
        counts["Email matches"] += sum(
            address != ("noreply" + "@example.com") for address in addresses.splitlines()
        )

    print(f"Tracked files: {len(files) - 1}")
    for category, count in counts.items():
        print(f"{category}: {count}")
    return int(any(counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
