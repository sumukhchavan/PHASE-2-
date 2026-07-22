"""
utils.py
────────
Pure utility functions shared across the simulation module.

Rules:
  - No class instances — only module-level functions.
  - No side effects — every function is a pure transformation.
  - No state — nothing is stored between calls.
  - Imports nothing from within simulation/ — only stdlib.

All functions are fully typed and raise explicit exceptions
on invalid inputs rather than silently returning wrong results.
"""

from __future__ import annotations

import time
import uuid
import math
from typing import Optional


# ──────────────────────────────────────────────────────────────────────────────
# Identity Generation
# ──────────────────────────────────────────────────────────────────────────────

def generate_packet_id() -> str:
    """
    Generate a globally unique packet identifier.

    Returns a short 12-character hex string derived from a UUID4.
    Short enough to display in a UI, long enough to be collision-free
    for any realistic simulation run.

    Returns
    -------
    str
        A 12-character lowercase hex string (e.g. 'a3f9b12c04e1').
    """
    return uuid.uuid4().hex[:12]


def generate_subscription_id() -> str:
    """
    Generate a unique identifier for an event bus subscription.

    Used by EventBus.subscribe() so callers can later call unsubscribe()
    with the returned token.

    Returns
    -------
    str
        A full 32-character UUID4 hex string.
    """
    return uuid.uuid4().hex


def generate_link_id(node_a: str, node_b: str) -> str:
    """
    Generate a deterministic link identifier from two node IDs.

    Always sorts the nodes alphabetically so link_id("a","b") == link_id("b","a").

    Parameters
    ----------
    node_a : str
        First node ID.
    node_b : str
        Second node ID.

    Returns
    -------
    str
        Link ID in the form "node_a--node_b" (alphabetically sorted).
    """
    a, b = sorted([node_a, node_b])
    return f"{a}--{b}"


# ──────────────────────────────────────────────────────────────────────────────
# Time Utilities
# ──────────────────────────────────────────────────────────────────────────────

def unix_now() -> float:
    """
    Return the current Unix timestamp as a float.

    Returns
    -------
    float
        Seconds since the Unix epoch (e.g. 1720541400.512).
    """
    return time.time()


def format_timestamp(ts: float) -> str:
    """
    Format a Unix timestamp as a human-readable string.

    Parameters
    ----------
    ts : float
        Unix timestamp.

    Returns
    -------
    str
        Formatted string in 'YYYY-MM-DD HH:MM:SS.mmm' format.
    """
    import datetime
    dt = datetime.datetime.fromtimestamp(ts)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def format_duration(seconds: float) -> str:
    """
    Format a duration in seconds as a human-readable string.

    Parameters
    ----------
    seconds : float
        Duration in seconds (may be fractional).

    Returns
    -------
    str
        Human-readable duration, e.g. '1h 02m 32s', '5m 03s', '45s', '0.4s'.

    Examples
    --------
    >>> format_duration(3752.0)
    '1h 02m 32s'
    >>> format_duration(303.0)
    '5m 03s'
    >>> format_duration(45.0)
    '45s'
    >>> format_duration(0.4)
    '0.4s'
    """
    if seconds < 1.0:
        return f"{seconds:.1f}s"

    total = int(seconds)
    hours   = total // 3600
    minutes = (total % 3600) // 60
    secs    = total % 60

    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


# ──────────────────────────────────────────────────────────────────────────────
# Data Formatting
# ──────────────────────────────────────────────────────────────────────────────

def format_bytes(byte_count: int) -> str:
    """
    Format a byte count as a human-readable size string.

    Parameters
    ----------
    byte_count : int
        Number of bytes.

    Returns
    -------
    str
        Formatted string with appropriate unit (B, KB, MB, GB).

    Examples
    --------
    >>> format_bytes(500)
    '500 B'
    >>> format_bytes(182400)
    '178.1 KB'
    >>> format_bytes(12601600)
    '12.0 MB'
    """
    if byte_count < 1024:
        return f"{byte_count} B"
    if byte_count < 1024 ** 2:
        return f"{byte_count / 1024:.1f} KB"
    if byte_count < 1024 ** 3:
        return f"{byte_count / (1024 ** 2):.1f} MB"
    return f"{byte_count / (1024 ** 3):.2f} GB"


def format_rate(count_per_sec: float, unit: str = "pps") -> str:
    """
    Format a per-second rate with appropriate suffix.

    Parameters
    ----------
    count_per_sec : float
        The rate value.
    unit : str
        The unit label (default 'pps' for packets-per-second).

    Returns
    -------
    str
        Formatted rate string.

    Examples
    --------
    >>> format_rate(1420.0)
    '1,420 pps'
    >>> format_rate(0.5)
    '0.5 pps'
    """
    if count_per_sec >= 1000:
        return f"{count_per_sec:,.0f} {unit}"
    return f"{count_per_sec:.1f} {unit}"


# ──────────────────────────────────────────────────────────────────────────────
# Mathematics
# ──────────────────────────────────────────────────────────────────────────────

def lerp(a: float, b: float, t: float) -> float:
    """
    Linear interpolation between two values.

    Returns the value that is fraction t of the way from a to b.
    t=0.0 returns a exactly; t=1.0 returns b exactly.

    Parameters
    ----------
    a : float
        Start value.
    b : float
        End value.
    t : float
        Interpolation factor (0.0–1.0). Values outside this range
        are NOT clamped — callers are responsible for clamping if needed.

    Returns
    -------
    float
        Interpolated value.

    Examples
    --------
    >>> lerp(0.0, 1.0, 0.5)
    0.5
    >>> lerp(0.1, 0.9, 0.25)
    0.3
    """
    return a + (b - a) * t


def clamp(value: float, min_val: float, max_val: float) -> float:
    """
    Clamp a value between a minimum and maximum.

    Parameters
    ----------
    value : float
        The value to clamp.
    min_val : float
        Lower bound (inclusive).
    max_val : float
        Upper bound (inclusive).

    Returns
    -------
    float
        value if min_val <= value <= max_val, else the nearer bound.

    Raises
    ------
    ValueError
        If min_val > max_val.
    """
    if min_val > max_val:
        raise ValueError(
            f"clamp: min_val ({min_val}) must be <= max_val ({max_val})"
        )
    return max(min_val, min(max_val, value))


def safe_divide(
    numerator: float,
    denominator: float,
    default: float = 0.0,
) -> float:
    """
    Divide numerator by denominator, returning default if denominator is zero.

    Parameters
    ----------
    numerator : float
    denominator : float
    default : float
        Value to return when denominator == 0 (default 0.0).

    Returns
    -------
    float
    """
    if denominator == 0.0:
        return default
    return numerator / denominator


def rolling_average(
    new_value: float,
    current_avg: float,
    count: int,
) -> float:
    """
    Compute an incremental rolling average.

    Incorporates new_value into an existing average without storing
    all previous values. Suitable for live statistics that update per-tick.

    Parameters
    ----------
    new_value : float
        The latest observed value.
    current_avg : float
        The current average (before incorporating new_value).
    count : int
        The total number of observations INCLUDING new_value.

    Returns
    -------
    float
        Updated average.

    Examples
    --------
    >>> rolling_average(10.0, 0.0, 1)   # first observation
    10.0
    >>> rolling_average(20.0, 10.0, 2)  # second observation
    15.0
    """
    if count <= 0:
        return new_value
    return current_avg + (new_value - current_avg) / count


def distance(x1: float, y1: float, x2: float, y2: float) -> float:
    """
    Euclidean distance between two 2D points.

    Parameters
    ----------
    x1, y1 : float  Source coordinates.
    x2, y2 : float  Destination coordinates.

    Returns
    -------
    float
        Distance in the same units as the inputs.
    """
    return math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)


# ──────────────────────────────────────────────────────────────────────────────
# Validation Helpers
# ──────────────────────────────────────────────────────────────────────────────

def validate_range(
    value: float,
    min_val: float,
    max_val: float,
    name: str = "value",
) -> None:
    """
    Assert that a numeric value is within an inclusive range.

    Parameters
    ----------
    value : float
        The value to validate.
    min_val : float
        Minimum allowed value (inclusive).
    max_val : float
        Maximum allowed value (inclusive).
    name : str
        Human-readable field name for the error message.

    Raises
    ------
    ValueError
        If value is outside [min_val, max_val].
    """
    if not (min_val <= value <= max_val):
        raise ValueError(
            f"'{name}' must be between {min_val} and {max_val}, got {value}"
        )


def validate_non_empty_string(value: str, name: str = "value") -> None:
    """
    Assert that a string is not empty or whitespace-only.

    Parameters
    ----------
    value : str
        The string to validate.
    name : str
        Human-readable field name for the error message.

    Raises
    ------
    ValueError
        If value is empty or whitespace only.
    TypeError
        If value is not a string.
    """
    if not isinstance(value, str):
        raise TypeError(f"'{name}' must be a string, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"'{name}' must not be empty or whitespace")
