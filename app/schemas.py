"""Pydantic request schemas. Validation rules live in app.validators."""

from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .validators import (
    normalize_email,
    normalize_insurance_member_id,
    normalize_name,
    normalize_phone,
    normalize_preferred_language,
    normalize_sex,
    normalize_state,
    normalize_zip,
    optional_text,
    parse_date_of_birth,
    required_text,
)

REQUIRED_FIELDS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "date_of_birth",
    "sex",
    "phone_number",
    "address_line_1",
    "city",
    "state",
    "zip_code",
)

OPTIONAL_FIELDS: tuple[str, ...] = (
    "email",
    "address_line_2",
    "insurance_provider",
    "insurance_member_id",
    "preferred_language",
    "emergency_contact_name",
    "emergency_contact_phone",
)

ALL_PATIENT_FIELDS: tuple[str, ...] = REQUIRED_FIELDS + OPTIONAL_FIELDS

_EXAMPLE_PATIENT: dict[str, Any] = {
    "first_name": "Jane",
    "last_name": "Doe",
    "date_of_birth": "03/14/1985",
    "sex": "Female",
    "phone_number": "(202) 555-0147",
    "email": "jane.doe@example.com",
    "address_line_1": "123 Maple Street",
    "address_line_2": "Apt 4B",
    "city": "Springfield",
    "state": "IL",
    "zip_code": "62704",
    "insurance_provider": "Blue Cross Blue Shield",
    "insurance_member_id": "BCB123456789",
    "preferred_language": "English",
    "emergency_contact_name": "John Doe",
    "emergency_contact_phone": "(202) 555-0148",
}


class Sex(str, Enum):
    MALE = "Male"
    FEMALE = "Female"
    OTHER = "Other"
    DECLINE_TO_ANSWER = "Decline to Answer"


class PatientCreate(BaseModel):
    """Payload for POST /patients (and for re-validating a merged update)."""

    model_config = ConfigDict(
        extra="forbid",
        use_enum_values=True,
        json_schema_extra={"example": _EXAMPLE_PATIENT},
    )

    first_name: str = Field(description="Legal first name (1-50 letters, hyphens or apostrophes).", examples=["Jane"])
    last_name: str = Field(description="Legal last name (1-50 letters, hyphens or apostrophes).", examples=["Doe"])
    date_of_birth: date = Field(
        description="Date of birth in MM/DD/YYYY or YYYY-MM-DD format. Cannot be in the future.",
        examples=["03/14/1985"],
    )
    sex: Sex = Field(description="Male, Female, Other, or Decline to Answer.", examples=["Female"])
    phone_number: str = Field(description="Valid 10-digit U.S. phone number.", examples=["(202) 555-0147"])
    email: str | None = Field(default=None, description="Optional email address.", examples=["jane.doe@example.com"])
    address_line_1: str = Field(description="Street address.", examples=["123 Maple Street"])
    address_line_2: str | None = Field(default=None, description="Optional apartment, suite, or unit.", examples=["Apt 4B"])
    city: str = Field(description="City (1-100 characters).", examples=["Springfield"])
    state: str = Field(description="2-letter U.S. state abbreviation (full state names are converted).", examples=["IL"])
    zip_code: str = Field(description="5-digit ZIP or ZIP+4 (12345 or 12345-6789).", examples=["62704"])
    insurance_provider: str | None = Field(default=None, description="Optional insurance company name.", examples=["Blue Cross Blue Shield"])
    insurance_member_id: str | None = Field(default=None, description="Optional alphanumeric member/subscriber ID.", examples=["BCB123456789"])
    preferred_language: str = Field(default="English", description="Optional preferred language. Defaults to English.", examples=["English"])
    emergency_contact_name: str | None = Field(default=None, description="Optional emergency contact full name.", examples=["John Doe"])
    emergency_contact_phone: str | None = Field(default=None, description="Optional emergency contact U.S. phone number.", examples=["(202) 555-0148"])

    @field_validator("first_name", mode="before")
    @classmethod
    def _validate_first_name(cls, value: Any) -> str:
        return normalize_name(value, "First name")

    @field_validator("last_name", mode="before")
    @classmethod
    def _validate_last_name(cls, value: Any) -> str:
        return normalize_name(value, "Last name")

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def _validate_date_of_birth(cls, value: Any) -> date:
        return parse_date_of_birth(value)

    @field_validator("sex", mode="before")
    @classmethod
    def _validate_sex(cls, value: Any) -> str:
        return normalize_sex(value)

    @field_validator("phone_number", mode="before")
    @classmethod
    def _validate_phone_number(cls, value: Any) -> str:
        return normalize_phone(value, "Phone number")

    @field_validator("email", mode="before")
    @classmethod
    def _validate_email(cls, value: Any) -> str | None:
        return normalize_email(value)

    @field_validator("address_line_1", mode="before")
    @classmethod
    def _validate_address_line_1(cls, value: Any) -> str:
        return required_text(value, "Street address", 200)

    @field_validator("address_line_2", mode="before")
    @classmethod
    def _validate_address_line_2(cls, value: Any) -> str | None:
        return optional_text(value, "Apartment or suite", 200)

    @field_validator("city", mode="before")
    @classmethod
    def _validate_city(cls, value: Any) -> str:
        return required_text(value, "City", 100)

    @field_validator("state", mode="before")
    @classmethod
    def _validate_state(cls, value: Any) -> str:
        return normalize_state(value)

    @field_validator("zip_code", mode="before")
    @classmethod
    def _validate_zip_code(cls, value: Any) -> str:
        return normalize_zip(value)

    @field_validator("insurance_provider", mode="before")
    @classmethod
    def _validate_insurance_provider(cls, value: Any) -> str | None:
        return optional_text(value, "Insurance provider", 120)

    @field_validator("insurance_member_id", mode="before")
    @classmethod
    def _validate_insurance_member_id(cls, value: Any) -> str | None:
        return normalize_insurance_member_id(value)

    @field_validator("preferred_language", mode="before")
    @classmethod
    def _validate_preferred_language(cls, value: Any) -> str:
        return normalize_preferred_language(value)

    @field_validator("emergency_contact_name", mode="before")
    @classmethod
    def _validate_emergency_contact_name(cls, value: Any) -> str | None:
        return optional_text(value, "Emergency contact name", 120)

    @field_validator("emergency_contact_phone", mode="before")
    @classmethod
    def _validate_emergency_contact_phone(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = value.strip() if isinstance(value, str) else value
        if cleaned in ("", None):
            return None
        return normalize_phone(cleaned, "Emergency contact phone number")


class PatientUpdate(BaseModel):
    """Payload for PUT /patients/{id}. Only provided fields are changed."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    first_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    sex: Sex | None = None
    phone_number: str | None = None
    email: str | None = None
    address_line_1: str | None = None
    address_line_2: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    insurance_provider: str | None = None
    insurance_member_id: str | None = None
    preferred_language: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None

    # Validators return None untouched for required fields; the service layer
    # merges the update into the stored record and validates it as a full
    # record, which produces a field-specific error for null required values.

    @field_validator("first_name", mode="before")
    @classmethod
    def _validate_first_name(cls, value: Any) -> str | None:
        return None if value is None else normalize_name(value, "First name")

    @field_validator("last_name", mode="before")
    @classmethod
    def _validate_last_name(cls, value: Any) -> str | None:
        return None if value is None else normalize_name(value, "Last name")

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def _validate_date_of_birth(cls, value: Any) -> date | None:
        return None if value is None else parse_date_of_birth(value)

    @field_validator("sex", mode="before")
    @classmethod
    def _validate_sex(cls, value: Any) -> str | None:
        return None if value is None else normalize_sex(value)

    @field_validator("phone_number", mode="before")
    @classmethod
    def _validate_phone_number(cls, value: Any) -> str | None:
        return None if value is None else normalize_phone(value, "Phone number")

    @field_validator("email", mode="before")
    @classmethod
    def _validate_email(cls, value: Any) -> str | None:
        return normalize_email(value)

    @field_validator("address_line_1", mode="before")
    @classmethod
    def _validate_address_line_1(cls, value: Any) -> str | None:
        return None if value is None else required_text(value, "Street address", 200)

    @field_validator("address_line_2", mode="before")
    @classmethod
    def _validate_address_line_2(cls, value: Any) -> str | None:
        return optional_text(value, "Apartment or suite", 200)

    @field_validator("city", mode="before")
    @classmethod
    def _validate_city(cls, value: Any) -> str | None:
        return None if value is None else required_text(value, "City", 100)

    @field_validator("state", mode="before")
    @classmethod
    def _validate_state(cls, value: Any) -> str | None:
        return None if value is None else normalize_state(value)

    @field_validator("zip_code", mode="before")
    @classmethod
    def _validate_zip_code(cls, value: Any) -> str | None:
        return None if value is None else normalize_zip(value)

    @field_validator("insurance_provider", mode="before")
    @classmethod
    def _validate_insurance_provider(cls, value: Any) -> str | None:
        return optional_text(value, "Insurance provider", 120)

    @field_validator("insurance_member_id", mode="before")
    @classmethod
    def _validate_insurance_member_id(cls, value: Any) -> str | None:
        return normalize_insurance_member_id(value)

    @field_validator("preferred_language", mode="before")
    @classmethod
    def _validate_preferred_language(cls, value: Any) -> str | None:
        if value is None:
            return None
        return normalize_preferred_language(value)

    @field_validator("emergency_contact_name", mode="before")
    @classmethod
    def _validate_emergency_contact_name(cls, value: Any) -> str | None:
        return optional_text(value, "Emergency contact name", 120)

    @field_validator("emergency_contact_phone", mode="before")
    @classmethod
    def _validate_emergency_contact_phone(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = value.strip() if isinstance(value, str) else value
        if cleaned in ("", None):
            return None
        return normalize_phone(cleaned, "Emergency contact phone number")
