"""
api/exceptions.py
─────────────────
Custom exception hierarchy for the API integration layer.

All exceptions carry an HTTP status code so that middleware can convert
them directly into consistent JSON error responses without requiring
try/except in every route handler.

Usage
-----
    from api.exceptions import ValidationError, ServiceUnavailableError

    def some_route():
        if "count" not in data:
            raise ValidationError("'count' field is required.")

        if not service.is_available():
            raise ServiceUnavailableError("Simulation engine is not running.")

The middleware in api/middleware.py catches all APIException subclasses
and converts them to the standard error JSON format.
"""

from __future__ import annotations


class APIException(Exception):
    """
    Base exception for all API layer errors.

    Parameters
    ----------
    message : str
        Human-readable error description returned to the client.
    status_code : int
        HTTP status code for the response (default 500).
    """

    status_code: int = 500

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code

    def to_dict(self) -> dict:
        """Return a JSON-safe representation of this error."""
        return {
            "error_type": type(self).__name__,
            "message":    self.message,
            "status_code": self.status_code,
        }

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status_code}, msg={self.message!r})"


class ValidationError(APIException):
    """
    Raised when incoming request data fails validation.

    HTTP 400 Bad Request.

    Examples
    --------
    - Missing required field
    - Field value out of allowed range
    - Invalid enum value (e.g. unknown simulation mode)
    - Malformed JSON body
    """
    status_code: int = 400

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class NotFoundError(APIException):
    """
    Raised when a requested resource does not exist.

    HTTP 404 Not Found.
    """
    status_code: int = 404

    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__(message, status_code=404)


class ServiceUnavailableError(APIException):
    """
    Raised when a backing service (simulation, controller, dashboard)
    is not reachable or not in the correct state.

    HTTP 503 Service Unavailable.

    Examples
    --------
    - Simulation not running when a stop is requested
    - Ryu controller not reachable
    - SimulationManager not initialized
    """
    status_code: int = 503

    def __init__(self, message: str = "Service is currently unavailable.") -> None:
        super().__init__(message, status_code=503)


class ConflictError(APIException):
    """
    Raised when an operation conflicts with the current system state.

    HTTP 409 Conflict.

    Examples
    --------
    - Start simulation called while simulation is already running
    - Pause called while simulation is already paused
    """
    status_code: int = 409

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class InternalError(APIException):
    """
    Raised for unexpected internal errors that are NOT validation issues.

    HTTP 500 Internal Server Error.
    Should be used sparingly — prefer specific exception types.
    """
    status_code: int = 500

    def __init__(self, message: str = "An unexpected internal error occurred.") -> None:
        super().__init__(message, status_code=500)
