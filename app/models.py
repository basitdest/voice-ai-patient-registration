"""Database models: patient demographics and optional call transcripts."""

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .serialization import utc_now


class Patient(Base):
    __tablename__ = "patients"

    patient_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Required demographics
    first_name: Mapped[str] = mapped_column(String(50), nullable=False)
    last_name: Mapped[str] = mapped_column(String(50), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    sex: Mapped[str] = mapped_column(String(20), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    address_line_1: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(2), nullable=False)
    zip_code: Mapped[str] = mapped_column(String(10), nullable=False)

    # Optional demographics
    email: Mapped[str | None] = mapped_column(String(254))
    address_line_2: Mapped[str | None] = mapped_column(String(200))
    insurance_provider: Mapped[str | None] = mapped_column(String(120))
    insurance_member_id: Mapped[str | None] = mapped_column(String(64))
    preferred_language: Mapped[str] = mapped_column(String(50), nullable=False, default="English")
    emergency_contact_name: Mapped[str | None] = mapped_column(String(120))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(10))

    # Bookkeeping
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    calls: Mapped[list["CallLog"]] = relationship(back_populates="patient")

    # Portable constraints (work on both SQLite and PostgreSQL). Format rules
    # such as name characters and date validity are enforced in the API layer.
    __table_args__ = (
        CheckConstraint(
            "sex IN ('Male', 'Female', 'Other', 'Decline to Answer')",
            name="ck_patients_sex",
        ),
        CheckConstraint("length(first_name) BETWEEN 1 AND 50", name="ck_patients_first_name_length"),
        CheckConstraint("length(last_name) BETWEEN 1 AND 50", name="ck_patients_last_name_length"),
        CheckConstraint("length(phone_number) = 10", name="ck_patients_phone_length"),
        CheckConstraint("length(address_line_1) BETWEEN 1 AND 200", name="ck_patients_address1_length"),
        CheckConstraint("length(city) BETWEEN 1 AND 100", name="ck_patients_city_length"),
        CheckConstraint("length(state) = 2", name="ck_patients_state_length"),
        CheckConstraint("length(zip_code) BETWEEN 5 AND 10", name="ck_patients_zip_length"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Patient {self.patient_id} {self.first_name} {self.last_name}>"


class CallLog(Base):
    """A Vapi call, optionally linked to the patient it created or updated.

    Populated from tool-call context (patient link) and the end-of-call report
    (transcript, summary, recording URL).
    """

    __tablename__ = "call_logs"

    vapi_call_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("patients.patient_id"), nullable=True, index=True
    )
    caller_number: Mapped[str | None] = mapped_column(String(20))
    transcript: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    recording_url: Mapped[str | None] = mapped_column(Text)
    ended_reason: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    patient: Mapped[Patient | None] = relationship(back_populates="calls")
