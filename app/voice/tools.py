"""Vapi tool schemas and server-side execution.

Vapi sends a `tool-calls` webhook containing the tool name and arguments. Each
handler returns a flat JSON string that Vapi places in the LLM's context. The
LLM reads `ok`, `error`, and `errors` to decide what to say or re-ask.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import call_logs, services
from ..errors import format_pydantic_errors
from ..schemas import ALL_PATIENT_FIELDS, PatientCreate, PatientUpdate
from ..serialization import voice_patient_view
from ..validators import SEX_VALUES, normalize_phone

logger = logging.getLogger("app.voice.tools")


@dataclass
class CallContext:
    """Vapi call details passed along to tool handlers."""

    call_id: str | None = None
    caller_number: str | None = None


# ---------------------------------------------------------------------------
# Tool definitions (sent to Vapi when provisioning the assistant)
# ---------------------------------------------------------------------------

_SAVE_PATIENT_PROPERTIES: dict[str, Any] = {
    "mode": {
        "type": "string",
        "enum": ["create", "update"],
        "description": "Use 'create' to register a new patient. Use 'update' to change an existing record (requires patient_id).",
    },
    "patient_id": {
        "type": "string",
        "description": "The existing patient's UUID from lookup_patient. Required when mode is 'update'; omit when mode is 'create'.",
    },
    "first_name": {"type": "string", "description": "First name as confirmed by the caller."},
    "last_name": {"type": "string", "description": "Last name as confirmed by the caller."},
    "date_of_birth": {
        "type": "string",
        "description": "Date of birth as MM/DD/YYYY, for example 03/14/1985. Must be a real date in the past.",
    },
    "sex": {
        "type": "string",
        "enum": list(SEX_VALUES),
        "description": "Male, Female, Other, or Decline to Answer.",
    },
    "phone_number": {
        "type": "string",
        "description": "10-digit U.S. phone number, for example 2025550147. Formatting is accepted.",
    },
    "email": {"type": "string", "description": "Email address. Omit if the caller did not provide one."},
    "address_line_1": {"type": "string", "description": "Street address, for example 123 Maple Street."},
    "address_line_2": {"type": "string", "description": "Apartment, suite, or unit. Omit if none."},
    "city": {"type": "string", "description": "City name."},
    "state": {"type": "string", "description": "2-letter U.S. state abbreviation, for example CA or NY."},
    "zip_code": {"type": "string", "description": "5-digit ZIP code or ZIP+4, for example 62704 or 62704-1234."},
    "insurance_provider": {"type": "string", "description": "Insurance company name. Omit if not provided."},
    "insurance_member_id": {
        "type": "string",
        "description": "Alphanumeric insurance member or subscriber ID (letters and numbers only). Omit if not provided.",
    },
    "preferred_language": {
        "type": "string",
        "description": "Preferred language, for example English or Spanish. Defaults to English.",
    },
    "emergency_contact_name": {"type": "string", "description": "Emergency contact full name. Omit if not provided."},
    "emergency_contact_phone": {
        "type": "string",
        "description": "Emergency contact 10-digit U.S. phone number. Omit if not provided.",
    },
}


def build_lookup_patient_tool() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "lookup_patient",
            "description": (
                "Look up an active patient record by U.S. phone number. Call this as soon as you have "
                "the caller's phone number (use caller ID at the start of the call if available), and "
                "again whenever the caller gives a different number. Returns found=true with the saved "
                "patient fields, or found=false when there is no matching record."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "phone_number": {
                        "type": "string",
                        "description": "U.S. phone number, ideally 10 digits. Formatting like (202) 555-0147 is accepted.",
                    }
                },
                "required": ["phone_number"],
            },
        },
        "async": False,
        "messages": [{"type": "request-start", "content": ""}],
    }


def build_save_patient_tool() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "save_patient",
            "description": (
                "Validate and save the patient record. Call this ONLY after the caller has explicitly "
                "confirmed the read-back. Use mode='create' for a new patient, or mode='update' with the "
                "existing patient_id and the complete confirmed set of fields (existing values plus changes). "
                "Returns ok=true with the saved patient, or ok=false with an error. When error is "
                "'validation_error', the 'errors' list names each field that must be corrected and re-asked. "
                "When error is 'server_error', apologize and retry once."
            ),
            "parameters": {
                "type": "object",
                "properties": _SAVE_PATIENT_PROPERTIES,
                "required": ["mode"],
            },
        },
        "async": False,
        "messages": [{"type": "request-start", "content": ""}],
    }


def build_end_call_tool(clinic_name: str) -> dict[str, Any]:
    """Vapi's built-in Hang Up tool with a bilingual goodbye message.

    No top-level `description` here: Vapi rejects the assistant payload with
    "each value in tools.property description should not exist" when the
    built-in endCall tool carries one. The system prompt explains when to use it.
    """
    return {
        "type": "endCall",
        "messages": [
            {
                "type": "request-start",
                "contents": [
                    {"type": "text", "language": "en", "text": f"Thanks for calling {clinic_name}. Goodbye."},
                    {"type": "text", "language": "es", "text": f"Gracias por llamar a {clinic_name}. Adiós."},
                ],
            }
        ],
    }


def build_tools(clinic_name: str) -> list[dict[str, Any]]:
    return [build_lookup_patient_tool(), build_save_patient_tool(), build_end_call_tool(clinic_name)]


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------


def _json(payload: dict[str, Any]) -> str:
    """Compact single-line JSON, as required by Vapi's tool result format."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _validation_error(details: list[dict[str, str]], message: str = "Some fields need correction.") -> str:
    return _json({"ok": False, "error": "validation_error", "message": message, "errors": details})


def _server_error() -> str:
    return _json(
        {
            "ok": False,
            "error": "server_error",
            "message": "The record could not be saved right now. Please try again.",
        }
    )


def parse_tool_arguments(raw: Any) -> dict[str, Any]:
    """Vapi may send arguments as an object or as a JSON string."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Tool arguments must be a JSON object.")


def _lookup_patient(db: Session, args: dict[str, Any]) -> str:
    try:
        phone = normalize_phone(args.get("phone_number"))
    except ValueError as exc:
        return _json({"ok": False, "found": False, "error": "invalid_phone_number", "message": str(exc)})

    matches = services.find_patients_by_phone(db, phone)
    if not matches:
        return _json({"ok": True, "found": False})
    return _json({"ok": True, "found": True, "patient": voice_patient_view(matches[0])})


def _save_patient(db: Session, args: dict[str, Any], context: CallContext) -> str:
    mode = str(args.get("mode") or "").strip().lower()
    if mode not in ("create", "update"):
        return _validation_error(
            [{"field": "mode", "message": "Mode must be either 'create' or 'update'."}],
            "Invalid save mode.",
        )

    # Ignore unknown keys and null values: the voice agent cannot express
    # "clear this field", and null fields must never wipe existing data.
    fields = {
        field: args[field]
        for field in ALL_PATIENT_FIELDS
        if field in args and args[field] is not None
    }

    if mode == "create":
        try:
            payload = PatientCreate.model_validate(fields)
        except ValidationError as exc:
            return _validation_error(format_pydantic_errors(exc))
        try:
            patient = services.create_patient(db, payload)
        except services.ServiceError:
            return _server_error()
        call_logs.link_call_to_patient(db, context.call_id, patient.patient_id, context.caller_number)
        logger.info(
            "Voice registration created: call_id=%s patient_id=%s",
            context.call_id,
            patient.patient_id,
        )
        return _json(
            {
                "ok": True,
                "mode": "create",
                "patient": voice_patient_view(patient),
                "message": "Patient registered successfully.",
            }
        )

    # Update mode
    raw_id = args.get("patient_id")
    try:
        patient_id = uuid.UUID(str(raw_id).strip())
    except (ValueError, AttributeError, TypeError):
        return _json(
            {
                "ok": False,
                "error": "patient_not_found",
                "message": "No patient record was found to update. Look up the patient again before updating.",
            }
        )

    try:
        payload = PatientUpdate.model_validate(fields)
    except ValidationError as exc:
        return _validation_error(format_pydantic_errors(exc))

    try:
        patient = services.update_patient(db, patient_id, payload)
    except services.PatientNotFoundError:
        return _json(
            {
                "ok": False,
                "error": "patient_not_found",
                "message": "No active patient record was found with that patient_id.",
            }
        )
    except services.PatientValidationError as exc:
        return _validation_error(exc.details)
    except services.ServiceError:
        return _server_error()

    call_logs.link_call_to_patient(db, context.call_id, patient.patient_id, context.caller_number)
    logger.info(
        "Voice registration updated: call_id=%s patient_id=%s",
        context.call_id,
        patient.patient_id,
    )
    return _json(
        {
            "ok": True,
            "mode": "update",
            "patient": voice_patient_view(patient),
            "message": "Patient record updated successfully.",
        }
    )


def execute_tool_call(db: Session, name: str, raw_arguments: Any, context: CallContext | None = None) -> str:
    """Run one tool call and return a flat JSON string for Vapi.

    All handled outcomes (including validation and database failures) are
    returned as `result` so the LLM can explain them; nothing here raises.
    """
    context = context or CallContext()
    try:
        args = parse_tool_arguments(raw_arguments)
    except (ValueError, json.JSONDecodeError):
        return _json(
            {
                "ok": False,
                "error": "invalid_arguments",
                "message": "The tool arguments could not be read. Please try again.",
            }
        )

    try:
        if name == "lookup_patient":
            return _lookup_patient(db, args)
        if name == "save_patient":
            return _save_patient(db, args, context)
        logger.warning("Unknown voice tool requested: %s", name)
        return _json({"ok": False, "error": "unknown_tool", "message": f"Unknown tool: {name}"})
    except Exception:
        # Whatever went wrong, the caller must hear something useful rather
        # than silence, so every failure becomes a spoken "try again" result.
        logger.exception("Unexpected failure while running voice tool %s", name)
        try:
            db.rollback()
        except Exception:  # pragma: no cover - defensive cleanup only
            logger.warning("Rollback after voice tool failure also failed", exc_info=True)
        return _server_error()
