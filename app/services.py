"""Patient service layer.

Both the REST API and the voice agent tools call these functions, so business
rules (validation, soft delete, lookup) live in exactly one place.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .errors import format_pydantic_errors
from .models import Patient
from .schemas import ALL_PATIENT_FIELDS, PatientCreate, PatientUpdate
from .serialization import iso_utc, serialize_patient, utc_now

logger = logging.getLogger("app.services")


class PatientNotFoundError(Exception):
    """No active (non-deleted) patient exists with the given id."""


class PatientValidationError(Exception):
    """A patient payload failed validation; carries per-field messages."""

    def __init__(self, details: list[dict[str, str]], message: str = "Patient validation failed."):
        super().__init__(message)
        self.details = details
        self.message = message


class ServiceError(Exception):
    """The database or another dependency failed unexpectedly."""


def _stored_values(patient: Patient) -> dict:
    return {field: getattr(patient, field) for field in ALL_PATIENT_FIELDS}


def _commit(db: Session, action: str) -> None:
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error while trying to %s a patient", action)
        raise ServiceError("The patient record could not be saved right now.") from None


def list_patients(
    db: Session,
    *,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    """List active patients, newest first, with optional exact-match filters."""
    stmt = select(Patient).where(Patient.deleted_at.is_(None))
    if last_name:
        stmt = stmt.where(func.lower(Patient.last_name) == last_name.lower())
    if date_of_birth:
        stmt = stmt.where(Patient.date_of_birth == date_of_birth)
    if phone_number:
        stmt = stmt.where(Patient.phone_number == phone_number)
    stmt = stmt.order_by(Patient.created_at.desc(), Patient.last_name.asc())
    return list(db.scalars(stmt).all())


def get_patient(db: Session, patient_id: uuid.UUID) -> Patient:
    """Return one active patient or raise PatientNotFoundError."""
    patient = db.get(Patient, patient_id)
    if patient is None or patient.deleted_at is not None:
        raise PatientNotFoundError(str(patient_id))
    return patient


def find_patients_by_phone(db: Session, phone_number: str) -> list[Patient]:
    """Return active patients with this 10-digit phone number, most recently updated first."""
    stmt = (
        select(Patient)
        .where(Patient.phone_number == phone_number, Patient.deleted_at.is_(None))
        .order_by(Patient.updated_at.desc(), Patient.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def create_patient(db: Session, payload: PatientCreate) -> Patient:
    patient = Patient(**payload.model_dump())
    db.add(patient)
    _commit(db, "create")
    db.refresh(patient)
    logger.info("Patient saved (create): %s", json.dumps(serialize_patient(patient), ensure_ascii=False))
    return patient


def update_patient(db: Session, patient_id: uuid.UUID, payload: PatientUpdate) -> Patient:
    """Apply a partial update, then re-validate the complete merged record."""
    patient = get_patient(db, patient_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise PatientValidationError(
            [{"field": "body", "message": "At least one field must be provided to update."}],
            "No fields to update.",
        )

    merged = _stored_values(patient)
    merged.update(changes)
    try:
        validated = PatientCreate.model_validate(merged)
    except ValidationError as exc:
        raise PatientValidationError(format_pydantic_errors(exc)) from None

    for field, value in validated.model_dump().items():
        setattr(patient, field, value)
    patient.updated_at = utc_now()

    _commit(db, "update")
    db.refresh(patient)
    logger.info("Patient saved (update): %s", json.dumps(serialize_patient(patient), ensure_ascii=False))
    return patient


def soft_delete_patient(db: Session, patient_id: uuid.UUID) -> Patient:
    """Mark a patient as deleted. The row stays in the database."""
    patient = get_patient(db, patient_id)
    now = utc_now()
    patient.deleted_at = now
    patient.updated_at = now

    _commit(db, "delete")
    db.refresh(patient)
    logger.info(
        "Patient soft-deleted: patient_id=%s deleted_at=%s",
        patient.patient_id,
        iso_utc(patient.deleted_at),
    )
    return patient
