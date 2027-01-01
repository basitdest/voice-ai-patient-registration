"""Field-level normalization and validation rules.

These helpers are the single source of truth for the patient data model. They
are used by the Pydantic schemas (REST API) and by the voice tools, and every
message they raise is written so it can be spoken back to a caller.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from email_validator import EmailNotValidError, validate_email

SEX_VALUES: tuple[str, ...] = ("Male", "Female", "Other", "Decline to Answer")

# 50 states plus the District of Columbia.
US_STATES: dict[str, str] = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}

_SEX_ALIASES: dict[str, str] = {
    "male": "Male",
    "female": "Female",
    "other": "Other",
    "non-binary": "Other",
    "nonbinary": "Other",
    "decline to answer": "Decline to Answer",
    "decline": "Decline to Answer",
    "prefer not to answer": "Decline to Answer",
    "prefer not to say": "Decline to Answer",
}

# Letters (including accented Latin letters) with single internal hyphens or
# apostrophes, e.g. O'Brien, Mary-Jane, Jose.
_NAME_RE = re.compile(r"^[A-Za-z\u00C0-\u024F]+(?:['-][A-Za-z\u00C0-\u024F]+)*$")
# Digits, spaces, parentheses, dots, hyphens, and an optional leading plus.
_PHONE_CHARS_RE = re.compile(r"^\+?[\d\s().-]+$")
_ZIP_RE = re.compile(r"^\d{5}(?:-\d{4})?$")
_MEMBER_ID_RE = re.compile(r"^[A-Za-z0-9]+$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")


def _as_clean_text(value: Any, label: str) -> str:
    """Trim text, replace control characters, and collapse repeated spaces."""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    without_controls = _CONTROL_CHARS_RE.sub(" ", value)
    return _WHITESPACE_RE.sub(" ", without_controls).strip()


def required_text(value: Any, label: str, max_length: int) -> str:
    if value is None:
        raise ValueError(f"{label} is required.")
    cleaned = _as_clean_text(value, label)
    if not cleaned:
        raise ValueError(f"{label} is required.")
    if len(cleaned) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer.")
    return cleaned


def optional_text(value: Any, label: str, max_length: int) -> str | None:
    if value is None:
        return None
    cleaned = _as_clean_text(value, label)
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer.")
    return cleaned


def normalize_name(value: Any, label: str) -> str:
    if value is None:
        raise ValueError(f"{label} is required.")
    cleaned = _as_clean_text(value, label)
    if not cleaned:
        raise ValueError(f"{label} is required.")
    if len(cleaned) > 50:
        raise ValueError(f"{label} must be 50 characters or fewer.")
    if not _NAME_RE.fullmatch(cleaned):
        raise ValueError(f"{label} may only contain letters, hyphens, and apostrophes.")
    return cleaned


def parse_date_of_birth(value: Any) -> date:
    """Accept a date or a string in MM/DD/YYYY or YYYY-MM-DD format."""
    dob: date | None = None

    if isinstance(value, datetime):
        dob = value.date()
    elif isinstance(value, date):
        dob = value
    elif isinstance(value, str):
        text = value.strip()
        for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                dob = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue

    if dob is None:
        raise ValueError("Date of birth must be a valid date in MM/DD/YYYY format, for example 03/14/1985.")
    if dob > date.today():
        raise ValueError("Date of birth cannot be in the future.")
    return dob


def normalize_sex(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Sex must be Male, Female, Other, or Decline to Answer.")
    key = " ".join(value.lower().split())
    if key in _SEX_ALIASES:
        return _SEX_ALIASES[key]
    raise ValueError("Sex must be Male, Female, Other, or Decline to Answer.")


def normalize_phone(value: Any, label: str = "Phone number") -> str:
    """Normalize a U.S. number to 10 digits. Accepts +1 and common formatting."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a valid 10-digit U.S. phone number.")
    raw = str(value).strip()
    if not raw or not _PHONE_CHARS_RE.fullmatch(raw):
        raise ValueError(f"{label} must be a valid 10-digit U.S. phone number.")
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(f"{label} must be a valid 10-digit U.S. phone number.")
    return digits


def normalize_zip(value: Any) -> str:
    if value is None:
        raise ValueError("ZIP code is required.")
    if not isinstance(value, str):
        raise ValueError("ZIP code must be 5 digits, or ZIP+4 like 12345-6789.")
    text = value.strip()
    if re.fullmatch(r"\d{9}", text):
        return f"{text[:5]}-{text[5:]}"
    if _ZIP_RE.fullmatch(text):
        return text
    raise ValueError("ZIP code must be 5 digits, or ZIP+4 like 12345-6789.")


def normalize_state(value: Any) -> str:
    """Return the 2-letter abbreviation. Full state names are also accepted."""
    if value is None:
        raise ValueError("State is required.")
    if not isinstance(value, str):
        raise ValueError("State must be a valid 2-letter U.S. state abbreviation, for example CA.")
    text = " ".join(value.split())
    if not text:
        raise ValueError("State is required.")
    if len(text) == 2 and text.upper() in US_STATES:
        return text.upper()
    for abbreviation, name in US_STATES.items():
        if text.lower() == name.lower():
            return abbreviation
    raise ValueError("State must be a valid 2-letter U.S. state abbreviation, for example CA or NY.")


def normalize_email(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Please provide a valid email address, or leave it blank.")
    text = value.strip()
    if not text:
        return None
    if len(text) > 254:
        raise ValueError("Email address must be 254 characters or fewer.")
    try:
        result = validate_email(text, check_deliverability=False)
    except EmailNotValidError:
        raise ValueError("Please provide a valid email address, or leave it blank.") from None
    return result.normalized


def normalize_insurance_member_id(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Insurance member ID must contain only letters and numbers.")
    text = _WHITESPACE_RE.sub("", _CONTROL_CHARS_RE.sub("", value)).strip()
    if not text:
        return None
    if len(text) > 64:
        raise ValueError("Insurance member ID must be 64 characters or fewer.")
    if not _MEMBER_ID_RE.fullmatch(text):
        raise ValueError("Insurance member ID may only contain letters and numbers.")
    return text


def normalize_preferred_language(value: Any) -> str:
    if value is None:
        return "English"
    cleaned = _as_clean_text(value, "Preferred language")
    if not cleaned:
        return "English"
    if len(cleaned) > 50:
        raise ValueError("Preferred language must be 50 characters or fewer.")
    return cleaned
