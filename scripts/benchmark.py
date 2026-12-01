"""Run from the repository root with PYTHONPATH=src python scripts/benchmark.py."""

import re
import subprocess
from fractions import Fraction
from pathlib import Path
from platform import machine, python_implementation, python_version, system
from statistics import median
from time import perf_counter

from lotbound import Stratum, audit, worst_case


ALPHA = Fraction(1, 20)
AUDIT_RUNS = 5
QUERY_RUNS = 3


def command_output(args):
    try:
        return subprocess.check_output(
            args, stderr=subprocess.DEVNULL, text=True, errors="replace", timeout=2
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_identifier():
    brand = ""
    if system() == "Darwin":
        brand = command_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"])
    elif system() == "Linux":
        try:
            lines = Path("/proc/cpuinfo").read_text(encoding="ascii", errors="replace").splitlines()
        except OSError:
            return machine()
        fields = {}
        for line in lines:
            key, _, value = line.partition(":")
            fields.setdefault(key.strip(), value.strip())
        brand = fields.get("model name", "")
        implementer = fields.get("CPU implementer", "")
        part = fields.get("CPU part", "")
        if not brand and all(re.fullmatch(r"0x[0-9a-fA-F]+", value) for value in (implementer, part)):
            return f"{machine()} (CPU implementer {implementer}, part {part})"
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()+@,-]{0,119}", brand):
        return brand
    return machine()


def git_revision():
    root = Path(__file__).resolve().parents[1]
    git = ["git", "-C", str(root)]
    toplevel = command_output(git + ["rev-parse", "--show-toplevel"])
    if not toplevel or Path(toplevel).resolve() != root:
        return "unavailable"
    script = "scripts/benchmark.py"
    if command_output(git + ["ls-files", "--error-unmatch", "--", script]) != script:
        return "unavailable"
    revision = command_output(git + ["rev-parse", "--verify", "HEAD"])
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        return "unavailable"
    changes = command_output(git + ["diff", "--name-only", "HEAD", "--", script, "src/lotbound"])
    if changes:
        return f"{revision} (benchmark or package files changed)"
    return revision


def measure(operation, runs):
    durations = []
    for _ in range(runs):
        start = perf_counter()
        result = operation()
        durations.append(perf_counter() - start)
    return result, durations


def print_timings(durations):
    measurements = ", ".join(f"{seconds:.6f}" for seconds in durations)
    print(f"  Individual wall times (s) {measurements}.")
    print(f"  Median wall time {median(durations):.6f} s over {len(durations)} runs.")


def main():
    print(f"{python_implementation()} {python_version()} on {system()} {machine()}", flush=True)
    print(f"CPU {cpu_identifier()}")
    print(f"Git revision {git_revision()}")
    sparse = tuple(
        Stratum(f"Zone {index}", 250_000, sample)
        for index, sample in enumerate((25, 50, 75, 100), 1)
    )
    dense = tuple(Stratum(f"Lot {index}", 8_000, 4_000) for index in range(1, 126))
    designs = (
        ("Million-unit sparse audit", sparse, "4 strata of 250,000 with samples of 25, 50, 75 and 100"),
        ("Many-stratum dense audit", dense, "125 strata of 8,000 with 4,000 sampled per stratum"),
    )
    for name, strata, setting in designs:
        print(f"\n{name}\n  {setting}. Alpha = {ALPHA}.", flush=True)
        result, durations = measure(lambda: audit(strata, alpha=ALPHA), AUDIT_RUNS)
        print_timings(durations)
        print(
            f"  Upper count {result.upper.total:,}. "
            f"First excluded {result.first_excluded.total:,}."
        )

    print(
        "\nFixed-total worst-case query\n"
        "  1 stratum of 1,000,000 with 500,000 sampled. K = 100,000.",
        flush=True,
    )
    strata = (Stratum("Lot", 1_000_000, 500_000),)
    witness, durations = measure(lambda: worst_case(strata, 100_000), QUERY_RUNS)
    print_timings(durations)
    numerator_bits = witness.probability.numerator.bit_length()
    denominator_bits = witness.probability.denominator.bit_length()
    print(
        f"  Exact probability uses a {numerator_bits:,}-bit numerator "
        f"and {denominator_bits:,}-bit denominator."
    )


if __name__ == "__main__":
    main()
