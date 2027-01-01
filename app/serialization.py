"""Timestamp helpers and JSON serializers shared by the API and voice tools."""

from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    """Current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    """Format a datetime as ISO 8601 in UTC with a trailing Z.

    SQLite returns naive datetimes, so naive values are treated as UTC.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_patient(patient: Any) -> dict[str, Any]:
    """Full API representation of a patient record."""
    return {
        "patient_id": str(patient.patient_id),
        "first_name": patient.first_name,
        "last_name": patient.last_name,
        "date_of_birth": patient.date_of_birth.isoformat(),
        "sex": patient.sex,
        "phone_number": patient.phone_number,
        "email": patient.email,
        "address_line_1": patient.address_line_1,
        "address_line_2": patient.address_line_2,
        "city": patient.city,
        "state": patient.state,
        "zip_code": patient.zip_code,
        "insurance_provider": patient.insurance_provider,
        "insurance_member_id": patient.insurance_member_id,
        "preferred_language": patient.preferred_language,
        "emergency_contact_name": patient.emergency_contact_name,
        "emergency_contact_phone": patient.emergency_contact_phone,
        "created_at": iso_utc(patient.created_at),
        "updated_at": iso_utc(patient.updated_at),
        "deleted_at": iso_utc(patient.deleted_at),
    }


def voice_patient_view(patient: Any) -> dict[str, Any]:
    """Compact patient representation returned to the voice LLM.

    Optional fields without a value are omitted to keep tool results small.
    """
    full = serialize_patient(patient)
    keep = (
        "patient_id",
        "first_name",
        "last_name",
        "date_of_birth",
        "sex",
        "phone_number",
        "email",
        "address_line_1",
        "address_line_2",
        "city",
        "state",
        "zip_code",
        "insurance_provider",
        "insurance_member_id",
        "preferred_language",
        "emergency_contact_name",
        "emergency_contact_phone",
    )
    return {key: full[key] for key in keep if full[key] is not None}


def serialize_call(call: Any) -> dict[str, Any]:
    """API representation of a stored call transcript/summary."""
    return {
        "call_id": call.vapi_call_id,
        "patient_id": str(call.patient_id) if call.patient_id else None,
        "caller_number": call.caller_number,
        "transcript": call.transcript,
        "summary": call.summary,
        "recording_url": call.recording_url,
        "ended_reason": call.ended_reason,
        "started_at": iso_utc(call.started_at),
        "ended_at": iso_utc(call.ended_at),
        "created_at": iso_utc(call.created_at),
    }
