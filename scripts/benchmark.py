"""Run from the repository root with PYTHONPATH=src python scripts/benchmark.py."""

import argparse
import re
import subprocess
from fractions import Fraction
from os import cpu_count
from pathlib import Path
from platform import mac_ver, machine, python_implementation, python_version, release, system
from statistics import median
from time import perf_counter

from lotbound import Stratum, audit, worst_case


ALPHA = Fraction(1, 20)
AUDIT_RUNS = 5
QUERY_RUNS = 3
SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()+@,-]{0,119}")


def command_output(args):
    try:
        return subprocess.check_output(
            args, stderr=subprocess.DEVNULL, text=True, errors="replace", timeout=2
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def os_release():
    name = system()
    if name == "Darwin":
        version = mac_ver()[0]
        if SAFE_LABEL.fullmatch(version):
            return f"macOS {version}"
    if name == "Linux":
        try:
            lines = Path("/etc/os-release").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            lines = ()
        for line in lines:
            key, _, value = line.partition("=")
            distribution = value.strip().strip('"')
            if key == "PRETTY_NAME" and SAFE_LABEL.fullmatch(distribution):
                return f"{distribution} (kernel {release()})"
    return f"{name} {release()}"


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
    if brand and SAFE_LABEL.fullmatch(brand):
        return brand
    return machine()


def git_checkout():
    root = Path(__file__).resolve().parents[1]
    git = ["git", "--no-optional-locks", "-C", str(root)]
    toplevel = command_output(git + ["rev-parse", "--show-toplevel"])
    if not toplevel or Path(toplevel).resolve() != root:
        return "unavailable", "unavailable"
    script = "scripts/benchmark.py"
    if command_output(git + ["ls-files", "--error-unmatch", "--", script]) != script:
        return "unavailable", "unavailable"
    revision = command_output(git + ["rev-parse", "--verify", "HEAD"])
    if not revision or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        return "unavailable", "unavailable"
    changes = command_output(git + ["status", "--porcelain", "--untracked-files=normal"])
    if changes is None:
        return revision, "unavailable"
    return revision, "modified" if changes else "clean"


def generic_label(value):
    if not SAFE_LABEL.fullmatch(value):
        raise argparse.ArgumentTypeError("use a short public hardware or software label without paths")
    return value


def print_environment():
    parser = argparse.ArgumentParser(description="Time deterministic LotBound operations.")
    parser.add_argument("--context", choices=("native", "virtual-machine", "unspecified"),
                        default="unspecified", help="relationship between the interpreter and the host")
    parser.add_argument("--host-os", type=generic_label, help="physical host OS and release for a VM")
    parser.add_argument("--host-cpu", type=generic_label, help="physical host CPU model for a VM")
    parser.add_argument("--virtualization", type=generic_label, help="public hypervisor or VM tool label")
    args = parser.parse_args()
    if args.context != "virtual-machine" and (args.host_os or args.host_cpu or args.virtualization):
        parser.error("host labels and virtualization require --context virtual-machine")

    current_os = os_release()
    current_cpu = cpu_identifier()
    revision, status = git_checkout()
    print(f"{python_implementation()} {python_version()} on {system()} {machine()}")
    print(f"OS release {current_os}")
    print(f"CPU {current_cpu}")
    print(f"Logical CPUs {cpu_count() or 'unavailable'}")
    print(f"Execution context {args.context}")
    if args.context == "native":
        print(f"Physical host {current_os}, {current_cpu}")
    elif args.context == "virtual-machine":
        print(f"Physical host {args.host_os or 'unreported'}, {args.host_cpu or 'unreported'}")
        print(f"Virtualization {args.virtualization or 'unreported'}")
    print(f"Git revision {revision}")
    print(f"Git checkout {status}", flush=True)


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
    print_environment()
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
