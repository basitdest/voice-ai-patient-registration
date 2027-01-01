"""Consistent JSON envelopes and exception handlers for the REST API."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("app.errors")


class ApiError(Exception):
    """An error that should be returned to the client in the standard envelope."""

    def __init__(self, status_code: int, code: str, message: str, details: list[dict[str, str]] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []


def ok(data: Any) -> dict[str, Any]:
    return {"data": data, "error": None}


def error_body(code: str, message: str, details: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "details": details or [],
        },
    }


def _clean_message(message: str) -> str:
    prefix = "Value error, "
    return message[len(prefix):] if message.startswith(prefix) else message


def format_pydantic_errors(exc: ValidationError) -> list[dict[str, str]]:
    """Turn a Pydantic ValidationError into simple {field, message} entries."""
    details: list[dict[str, str]] = []
    for err in exc.errors():
        loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path", "__root__")]
        field = ".".join(loc) or "request"
        if err.get("type") == "missing":
            message = f"{field.replace('_', ' ').capitalize()} is required."
        elif err.get("type") == "extra_forbidden":
            message = "Unknown field is not allowed."
        else:
            message = _clean_message(str(err.get("msg", "Invalid value.")))
        details.append({"field": field, "message": message})
    return details


def _request_validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    for err in exc.errors():
        loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
        field = ".".join(loc) or "body"
        err_type = err.get("type", "")
        if err_type == "missing" and field == "body":
            message = "Request body is required."
        elif err_type == "missing":
            message = f"{field.replace('_', ' ').capitalize()} is required."
        elif err_type == "extra_forbidden":
            message = "Unknown field is not allowed."
        else:
            message = _clean_message(str(err.get("msg", "Invalid value.")))
        details.append({"field": field, "message": message})
    return details


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        if any(err.get("type") == "json_invalid" for err in exc.errors()):
            return JSONResponse(
                status_code=400,
                content=error_body("bad_request", "Request body is not valid JSON."),
            )
        return JSONResponse(
            status_code=422,
            content=error_body(
                "validation_error",
                "Request validation failed.",
                _request_validation_details(exc),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_by_status = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
        }
        code = code_by_status.get(exc.status_code, "http_error")
        message = str(exc.detail) if exc.detail else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(code, message),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content=error_body("internal_error", "An unexpected error occurred. Please try again later."),
        )
