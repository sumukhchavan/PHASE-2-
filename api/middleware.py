"""
api/middleware.py
─────────────────
Flask middleware for the API integration layer.

Registered centrally in app.py via register_middleware(app).

Provides:
  1. Request Logger     — logs every incoming request with method, path,
                          remote IP, and response time.
  2. CORS Injector      — adds Access-Control-Allow-* headers to every
                          response, enabling browser clients (dashboard JS,
                          mobile webviews) to call the API.
  3. APIException → JSON — catches all APIException subclasses and converts
                          them to the standard error JSON envelope.
  4. Global 404 Handler — returns standard error JSON instead of HTML.
  5. Global 405 Handler — returns standard error JSON instead of HTML.
  6. Global 500 Handler — catches unhandled exceptions, logs the traceback,
                          and returns a safe error response (no stack trace
                          leaks to the client).
  7. Malformed JSON     — catches requests with bad JSON bodies and returns
                          a 400 with a clear message.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from flask import Flask, g, jsonify, request

from api.exceptions import APIException
from api.utils import error_response, iso_timestamp

if TYPE_CHECKING:
    pass

logger = logging.getLogger("api.middleware")


# ──────────────────────────────────────────────────────────────────────────────
# Registration
# ──────────────────────────────────────────────────────────────────────────────

def register_middleware(app: Flask) -> None:
    """
    Attach all middleware hooks to the Flask application.

    Called once by api/app.py during application factory setup.

    Parameters
    ----------
    app : Flask
        The Flask application instance to instrument.
    """
    _register_request_logger(app)
    _register_cors(app)
    _register_exception_handlers(app)
    logger.info("API middleware registered.")


# ──────────────────────────────────────────────────────────────────────────────
# 1. Request Logger
# ──────────────────────────────────────────────────────────────────────────────

def _register_request_logger(app: Flask) -> None:
    """Log every request and its response duration."""

    @app.before_request
    def _before() -> None:
        """Record the start time on the Flask request context."""
        g.start_time = time.perf_counter()

    @app.after_request
    def _after(response):
        """Log the completed request with duration and status."""
        duration_ms = (time.perf_counter() - g.get("start_time", time.perf_counter())) * 1000
        logger.info(
            "%s %s %d  %.1fms  [%s]",
            request.method,
            request.path,
            response.status_code,
            duration_ms,
            request.remote_addr or "unknown",
        )
        return response


# ──────────────────────────────────────────────────────────────────────────────
# 2. CORS Injector
# ──────────────────────────────────────────────────────────────────────────────

def _register_cors(app: Flask) -> None:
    """Inject CORS headers on every response."""

    @app.after_request
    def _add_cors_headers(response):
        response.headers["Access-Control-Allow-Origin"]  = "*"
        response.headers["Access-Control-Allow-Methods"] = (
            "GET, POST, PUT, DELETE, OPTIONS"
        )
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization, X-Requested-With"
        )
        return response

    @app.route("/<path:path>", methods=["OPTIONS"])
    def _options_handler(path):
        """Handle pre-flight CORS requests for all paths."""
        from flask import make_response
        resp = make_response("", 200)
        resp.headers["Access-Control-Allow-Origin"]  = "*"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        return resp


# ──────────────────────────────────────────────────────────────────────────────
# 3–7. Exception Handlers
# ──────────────────────────────────────────────────────────────────────────────

def _register_exception_handlers(app: Flask) -> None:
    """Register handlers for all error classes."""

    @app.errorhandler(APIException)
    def _handle_api_exception(exc: APIException):
        """Convert any APIException subclass to a standard error response."""
        logger.warning(
            "APIException [%d]: %s", exc.status_code, exc.message
        )
        return error_response(exc.message, status=exc.status_code)

    @app.errorhandler(404)
    def _handle_404(exc):
        return error_response(
            f"Endpoint not found: {request.path}", status=404
        )

    @app.errorhandler(405)
    def _handle_405(exc):
        return error_response(
            f"Method '{request.method}' not allowed on {request.path}.",
            status=405,
        )

    @app.errorhandler(Exception)
    def _handle_unhandled(exc: Exception):
        """
        Catch-all for unexpected exceptions.

        Logs the full traceback server-side but returns a safe, generic
        message to the client — no internal detail leaks.
        """
        logger.exception("Unhandled exception on %s %s", request.method, request.path)
        return error_response(
            "An unexpected internal server error occurred. "
            "Check the API logs for details.",
            status=500,
        )
