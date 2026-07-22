"""
api/utils.py
────────────
Shared utility functions for the API integration layer.

All response formatting goes through this module to guarantee that every
endpoint — success or error — returns the same JSON envelope structure.

Standard success response:
    {
        "success": true,
        "message": "Simulation started",
        "timestamp": "2026-07-10T18:20:00Z",
        "data": { ... }
    }

Standard error response:
    {
        "success": false,
        "error": "Invalid mode: INVALID_MODE",
        "timestamp": "2026-07-10T18:20:00Z"
    }

This module has NO imports from the project — it is a pure utility layer.
"""

from __future__ import annotations

import re
import socket
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import jsonify

from api.exceptions import ValidationError


# ──────────────────────────────────────────────────────────────────────────────
# Timestamp
# ──────────────────────────────────────────────────────────────────────────────

def iso_timestamp() -> str:
    """Return the current UTC time as an ISO 8601 string (with Z suffix)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ──────────────────────────────────────────────────────────────────────────────
# Response Builders
# ──────────────────────────────────────────────────────────────────────────────

def success_response(
    data: Any = None,
    message: str = "OK",
    status: int = 200,
) -> tuple:
    """
    Build a standardised success JSON response.

    Parameters
    ----------
    data : Any
        The payload to include under the "data" key. Can be a dict,
        list, string, or None.
    message : str
        Human-readable summary of the operation result.
    status : int
        HTTP status code (default 200).

    Returns
    -------
    tuple
        (flask.Response, int) — suitable for direct return from a route.
    """
    body: Dict[str, Any] = {
        "success":   True,
        "message":   message,
        "timestamp": iso_timestamp(),
    }
    if data is not None:
        body["data"] = data
    return jsonify(body), status


def error_response(
    error: str,
    status: int = 400,
    details: Optional[Any] = None,
) -> tuple:
    """
    Build a standardised error JSON response.

    Parameters
    ----------
    error : str
        Human-readable error description.
    status : int
        HTTP status code (default 400).
    details : Any | None
        Optional extra context (e.g. list of validation errors).

    Returns
    -------
    tuple
        (flask.Response, int) — suitable for direct return from a route.
    """
    body: Dict[str, Any] = {
        "success":   False,
        "error":     error,
        "timestamp": iso_timestamp(),
    }
    if details is not None:
        body["details"] = details
    return jsonify(body), status


# ──────────────────────────────────────────────────────────────────────────────
# Request Validators
# ──────────────────────────────────────────────────────────────────────────────

def validate_int_field(
    data: dict,
    key: str,
    min_val: int,
    max_val: int,
    default: Optional[int] = None,
) -> int:
    """
    Extract and validate an integer field from a request dict.

    Parameters
    ----------
    data : dict
        Parsed JSON body.
    key : str
        Field name to extract.
    min_val : int
        Minimum allowed value (inclusive).
    max_val : int
        Maximum allowed value (inclusive).
    default : int | None
        Value to use if key is not present. If None and key is missing,
        raises ValidationError.

    Returns
    -------
    int

    Raises
    ------
    ValidationError
        If the field is missing (no default), not an integer, or out of range.
    """
    if key not in data:
        if default is not None:
            return default
        raise ValidationError(f"Missing required field: '{key}'.")

    try:
        value = int(data[key])
    except (TypeError, ValueError):
        raise ValidationError(
            f"Field '{key}' must be an integer, got: {data[key]!r}."
        )

    if not (min_val <= value <= max_val):
        raise ValidationError(
            f"Field '{key}' must be between {min_val} and {max_val}, got {value}."
        )

    return value


def validate_str_field(
    data: dict,
    key: str,
    allowed: Optional[list] = None,
    default: Optional[str] = None,
) -> str:
    """
    Extract and validate a string field from a request dict.

    Parameters
    ----------
    data : dict
    key : str
    allowed : list | None
        If provided, the value must be one of these strings (case-insensitive).
    default : str | None
        Value to use if key is absent. If None and key is missing, raises.

    Returns
    -------
    str

    Raises
    ------
    ValidationError
    """
    if key not in data:
        if default is not None:
            return default
        raise ValidationError(f"Missing required field: '{key}'.")

    value = str(data[key]).strip()

    if not value:
        raise ValidationError(f"Field '{key}' must not be empty.")

    if allowed is not None:
        upper_allowed = [a.upper() for a in allowed]
        if value.upper() not in upper_allowed:
            raise ValidationError(
                f"Field '{key}' must be one of {allowed}, got: {value!r}."
            )

    return value


def validate_float_field(
    data: dict,
    key: str,
    min_val: float,
    max_val: float,
    default: Optional[float] = None,
) -> float:
    """
    Extract and validate a float field from a request dict.

    Raises
    ------
    ValidationError
    """
    if key not in data:
        if default is not None:
            return default
        raise ValidationError(f"Missing required field: '{key}'.")

    try:
        value = float(data[key])
    except (TypeError, ValueError):
        raise ValidationError(
            f"Field '{key}' must be a number, got: {data[key]!r}."
        )

    if not (min_val <= value <= max_val):
        raise ValidationError(
            f"Field '{key}' must be between {min_val} and {max_val}, got {value}."
        )

    return value


# ──────────────────────────────────────────────────────────────────────────────
# Network Utilities
# ──────────────────────────────────────────────────────────────────────────────

def tcp_reachable(host: str, port: int, timeout: float = 1.0) -> bool:
    """
    Check whether a TCP port is accepting connections.

    Used by health_api and controller_api to probe services without
    importing or instantiating them.

    Parameters
    ----------
    host : str
    port : int
    timeout : float
        Connection timeout in seconds.

    Returns
    -------
    bool
        True if a TCP connection was established, False otherwise.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False
