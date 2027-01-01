"""Patient REST endpoints.

Every response, including errors, uses the envelope
    {"data": ..., "error": null}  or  {"data": null, "error": {...}}.
Status codes used: 200 OK, 201 Created, 400 malformed id/filter/JSON,
404 not found, 422 validation failed, 500 unexpected server error.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from .. import call_logs, services
from ..database import get_db
from ..errors import ApiError, ok
from ..schemas import PatientCreate, PatientUpdate
from ..serialization import serialize_call, serialize_patient
from ..validators import normalize_phone, parse_date_of_birth

router = APIRouter(prefix="/patients", tags=["patients"])


def _parse_patient_id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError, TypeError):
        raise ApiError(
            400,
            "invalid_patient_id",
            "patient_id must be a valid UUID.",
            [{"field": "patient_id", "message": "Not a valid UUID."}],
        ) from None


def _not_found(patient_id: uuid.UUID) -> ApiError:
    return ApiError(404, "not_found", f"Patient {patient_id} was not found.")


def _filter_error(field: str, message: str) -> ApiError:
    return ApiError(400, "invalid_filter", message, [{"field": field, "message": message}])


@router.get("")
def list_patients(
    last_name: str | None = Query(default=None, description="Exact last name (case-insensitive)."),
    date_of_birth: str | None = Query(default=None, description="Date of birth as MM/DD/YYYY or YYYY-MM-DD."),
    phone_number: str | None = Query(default=None, description="U.S. phone number; formatting is ignored."),
    db: Session = Depends(get_db),
) -> dict:
    """List active patients, optionally filtered by last name, date of birth, and/or phone."""
    dob_filter = None
    phone_filter = None

    last_name_filter = (last_name or "").strip() or None

    if date_of_birth is not None and date_of_birth.strip():
        try:
            dob_filter = parse_date_of_birth(date_of_birth)
        except ValueError as exc:
            raise _filter_error("date_of_birth", str(exc)) from None

    if phone_number is not None and phone_number.strip():
        try:
            phone_filter = normalize_phone(phone_number)
        except ValueError as exc:
            raise _filter_error("phone_number", str(exc)) from None

    patients = services.list_patients(
        db,
        last_name=last_name_filter,
        date_of_birth=dob_filter,
        phone_number=phone_filter,
    )
    return ok({"patients": [serialize_patient(p) for p in patients], "count": len(patients)})


@router.post("", status_code=status.HTTP_201_CREATED)
def create_patient(payload: PatientCreate, response: Response, db: Session = Depends(get_db)) -> dict:
    """Register a new patient."""
    try:
        patient = services.create_patient(db, payload)
    except services.ServiceError as exc:
        raise ApiError(500, "internal_error", str(exc)) from None

    response.headers["Location"] = f"/patients/{patient.patient_id}"
    return ok(serialize_patient(patient))


@router.get("/{patient_id}")
def get_patient(patient_id: str, db: Session = Depends(get_db)) -> dict:
    """Return one active patient by id. Soft-deleted patients return 404."""
    parsed_id = _parse_patient_id(patient_id)
    try:
        patient = services.get_patient(db, parsed_id)
    except services.PatientNotFoundError:
        raise _not_found(parsed_id) from None
    return ok(serialize_patient(patient))


@router.put("/{patient_id}")
def update_patient(patient_id: str, payload: PatientUpdate, db: Session = Depends(get_db)) -> dict:
    """Partially update a patient. Only fields present in the body are changed."""
    parsed_id = _parse_patient_id(patient_id)
    try:
        patient = services.update_patient(db, parsed_id, payload)
    except services.PatientNotFoundError:
        raise _not_found(parsed_id) from None
    except services.PatientValidationError as exc:
        raise ApiError(422, "validation_error", exc.message, exc.details) from None
    except services.ServiceError as exc:
        raise ApiError(500, "internal_error", str(exc)) from None
    return ok(serialize_patient(patient))


@router.delete("/{patient_id}")
def delete_patient(patient_id: str, db: Session = Depends(get_db)) -> dict:
    """Soft-delete a patient: the row is kept and deleted_at is set."""
    parsed_id = _parse_patient_id(patient_id)
    try:
        patient = services.soft_delete_patient(db, parsed_id)
    except services.PatientNotFoundError:
        raise _not_found(parsed_id) from None
    except services.ServiceError as exc:
        raise ApiError(500, "internal_error", str(exc)) from None
    return ok(serialize_patient(patient))


@router.get("/{patient_id}/calls")
def list_patient_calls(patient_id: str, db: Session = Depends(get_db)) -> dict:
    """Return stored call transcripts/summaries linked to this patient."""
    parsed_id = _parse_patient_id(patient_id)
    try:
        services.get_patient(db, parsed_id)
    except services.PatientNotFoundError:
        raise _not_found(parsed_id) from None

    calls = call_logs.list_calls_for_patient(db, parsed_id)
    return ok({"calls": [serialize_call(call) for call in calls], "count": len(calls)})
