"""Vapi webhook: live tool calls and the end-of-call report.

Vapi sends every server message to POST /voice/vapi as {"message": {...}}.

* message.type == "tool-calls": run each requested tool and answer with
  {"results": [{"toolCallId": ..., "result": "<flat string>"}]}. Vapi only
  reads the body when the HTTP status is 200, so handled failures (validation
  errors, database errors) are reported inside `result`, never as a 4xx/5xx.
* message.type == "end-of-call-report": store the transcript, summary and
  metadata (idempotently, keyed by the Vapi call id).
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from .. import call_logs
from ..config import get_settings
from ..database import get_db
from ..errors import ApiError
from .tools import CallContext, execute_tool_call

logger = logging.getLogger("app.voice.webhook")

router = APIRouter(prefix="/voice", tags=["voice"])


def _call_context(message: dict[str, Any]) -> CallContext:
    """Pull the call id and caller's number out of a server message."""
    call = message.get("call") if isinstance(message.get("call"), dict) else {}
    customer = message.get("customer") if isinstance(message.get("customer"), dict) else {}
    call_customer = call.get("customer") if isinstance(call.get("customer"), dict) else {}
    caller_number = customer.get("number") or call_customer.get("number")
    call_id = call.get("id")
    return CallContext(
        call_id=str(call_id) if call_id else None,
        caller_number=str(caller_number) if caller_number else None,
    )


def _handle_tool_calls(db: Session, message: dict[str, Any]) -> dict[str, Any]:
    context = _call_context(message)
    tool_calls = message.get("toolCallList")
    if not isinstance(tool_calls, list):
        tool_calls = []

    results: list[dict[str, Any]] = []
    for tool_call in tool_calls:
        if not isinstance(tool_call, dict):
            continue
        tool_call_id = tool_call.get("id")
        function = tool_call.get("function") if isinstance(tool_call.get("function"), dict) else {}
        # Current payloads nest name/arguments under "function"; older ones
        # put them directly on the tool call. Support both.
        name = function.get("name") or tool_call.get("name") or ""
        arguments = function.get("arguments", tool_call.get("arguments"))

        logger.info(
            "Vapi tool call: call_id=%s tool=%s tool_call_id=%s",
            context.call_id,
            name,
            tool_call_id,
        )
        result = execute_tool_call(db, str(name), arguments, context)
        results.append({"toolCallId": tool_call_id, "result": result})

    return {"results": results}


def _handle_end_of_call(db: Session, message: dict[str, Any]) -> None:
    try:
        call_logs.save_call_report(db, message)
    except Exception:
        # The caller has already hung up; logging is all that is left to do.
        call = message.get("call") if isinstance(message.get("call"), dict) else {}
        logger.exception("Could not store end-of-call report for call %s", call.get("id"))


@router.post("/vapi")
async def vapi_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Single webhook endpoint for all Vapi server messages."""
    settings = get_settings()

    if settings.voice_webhook_secret:
        provided = request.headers.get("x-webhook-secret", "")
        if not secrets.compare_digest(provided.encode("utf-8"), settings.voice_webhook_secret.encode("utf-8")):
            logger.warning("Rejected Vapi webhook with missing or invalid secret header")
            raise ApiError(401, "unauthorized", "Invalid or missing webhook secret.")

    try:
        body = await request.json()
    except Exception:
        raise ApiError(400, "bad_request", "Request body must be valid JSON.") from None

    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, dict):
        raise ApiError(400, "bad_request", "Request body must contain a 'message' object.")

    message_type = message.get("type")

    if message_type == "tool-calls":
        return _handle_tool_calls(db, message)

    if message_type == "end-of-call-report":
        _handle_end_of_call(db, message)
        return {"status": "received"}

    if message_type == "status-update":
        call = message.get("call") if isinstance(message.get("call"), dict) else {}
        logger.info("Call status update: call_id=%s status=%s", call.get("id"), message.get("status"))
        return {"status": "received"}

    logger.debug("Ignoring Vapi server message type=%r", message_type)
    return {"status": "received"}
