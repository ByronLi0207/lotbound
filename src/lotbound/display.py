"""Format exact risks and confidence levels for terminal and HTML reports."""

import sys
from codecs import lookup
from fractions import Fraction
from io import TextIOWrapper
from typing import Optional

from .core import AuditResult, Stratum


def configure_console_output() -> None:
    """Escape unsupported characters on legacy stdout encodings."""
    stream = sys.stdout
    if (isinstance(stream, TextIOWrapper) and stream.errors in ("strict", "surrogateescape")
            and lookup(stream.encoding).name != "utf-8"):
        stream.reconfigure(errors="backslashreplace")


def largest_exception_allocation(result: AuditResult) -> Optional[tuple[Stratum, int]]:
    """Return the largest nonzero stratum allocation in the upper-bound witness."""
    allocation = max(
        zip(result.strata, result.upper.defects), key=lambda row: row[1], default=None,
    )
    return allocation if allocation is not None and allocation[1] else None


def _percent_label(scaled: int, places: int) -> str:
    whole, remainder = divmod(scaled, 10 ** places)
    if remainder == 0:
        return f"{whole}%"
    return f"{whole}.{remainder:0{places}d}".rstrip("0") + "%"


def percent(value: Fraction, *, places: int = 6, approximate_prefix: str = "") -> str:
    """Label a proportion as a percent without rounding a positive value to zero or one."""
    scale = 10 ** places
    scaled = value * 100 * scale
    rounded = round(scaled)
    if 0 < value < 1:
        if rounded == 0:
            return "<" + _percent_label(1, places)
        if rounded == 100 * scale:
            return ">" + _percent_label(100 * scale - 1, places)
    label = _percent_label(rounded, places)
    return approximate_prefix + label if scaled != rounded else label


def nominal_percent(value: Fraction) -> str:
    """Preserve all decimal risk digits accepted by the CLI."""
    return percent(value, places=12, approximate_prefix="approximately ")


def risk_relation(probability: Fraction, alpha: Fraction) -> str:
    if probability == alpha:
        return "equals alpha"
    return "above alpha" if probability > alpha else "below alpha"
