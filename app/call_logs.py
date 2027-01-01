"""Store Vapi call transcripts and summaries, linked to the patients they touch."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .models import CallLog
from .serialization import utc_now
from .validators import normalize_phone

logger = logging.getLogger("app.call_logs")


def _clean_caller_number(value: object) -> str | None:
    if not value:
        return None
    try:
        return normalize_phone(str(value), "Caller number")
    except ValueError:
        return None


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _truncate(value: object, length: int) -> str | None:
    if value is None:
        return None
    return str(value)[:length]


def link_call_to_patient(
    db: Session,
    call_id: str | None,
    patient_id: uuid.UUID,
    caller_number: str | None = None,
) -> None:
    """Associate a Vapi call with the patient it created or updated.

    This is best-effort: a failure here is logged and never undoes a saved
    patient record or changes what the caller hears.
    """
    if not call_id:
        return
    key = _truncate(call_id, 100)
    try:
        call = db.get(CallLog, key)
        if call is None:
            call = CallLog(
                vapi_call_id=key,
                patient_id=patient_id,
                caller_number=_clean_caller_number(caller_number),
            )
            db.add(call)
        else:
            call.patient_id = patient_id
            if call.caller_number is None:
                call.caller_number = _clean_caller_number(caller_number)
            call.updated_at = utc_now()
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Could not link call %s to patient %s", key, patient_id)


def save_call_report(db: Session, message: dict) -> CallLog | None:
    """Upsert the transcript, summary and metadata from a Vapi end-of-call report."""
    call_data = message.get("call") or {}
    call_id = call_data.get("id") or message.get("callId")
    if not call_id:
        logger.warning("Ignoring end-of-call report without a call id")
        return None

    artifact = message.get("artifact") or {}
    analysis = message.get("analysis") or {}
    customer = message.get("customer") or {}

    key = _truncate(call_id, 100)
    call = db.get(CallLog, key)
    if call is None:
        call = CallLog(vapi_call_id=key)
        db.add(call)

    updates = {
        "caller_number": _clean_caller_number(customer.get("number")),
        "transcript": artifact.get("transcript"),
        "summary": analysis.get("summary"),
        "recording_url": artifact.get("recordingUrl") or artifact.get("stereoRecordingUrl"),
        "ended_reason": _truncate(message.get("endedReason"), 100),
        "started_at": _parse_timestamp(message.get("startedAt")),
        "ended_at": _parse_timestamp(message.get("endedAt")),
    }
    for field, value in updates.items():
        if value is not None:
            setattr(call, field, value)
    call.updated_at = utc_now()

    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Could not store the end-of-call report for call %s", key)
        raise
    db.refresh(call)
    logger.info(
        "Stored call report: call_id=%s ended_reason=%s transcript_chars=%d patient_id=%s",
        call.vapi_call_id,
        call.ended_reason,
        len(call.transcript or ""),
        call.patient_id,
    )
    if call.transcript:
        # Conversations are also logged to stdout (captured by the host's log
        # viewer) in addition to being stored in the call_logs table.
        logger.info("Call transcript: call_id=%s\n%s", call.vapi_call_id, call.transcript)
    if call.summary:
        logger.info("Call summary: call_id=%s %s", call.vapi_call_id, call.summary)
    return call


def list_calls_for_patient(db: Session, patient_id: uuid.UUID) -> list[CallLog]:
    stmt = (
        select(CallLog)
        .where(CallLog.patient_id == patient_id)
        .order_by(CallLog.created_at.desc())
    )
    return list(db.scalars(stmt).all())
