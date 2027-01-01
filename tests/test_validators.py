"""Unit tests for the field-level normalization and validation rules."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.validators import (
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


@pytest.mark.parametrize("raw", ["Jane", "O'Brien", "Mary-Jane", "José", "D'Angelo-Smith", "  Jane  "])
def test_names_accept_letters_hyphens_and_apostrophes(raw):
    assert normalize_name(raw, "First name") == raw.strip()


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "Jane3", "Jane_Doe", "-Jane", "Jane-", "O''Brien", "Jane@Home", "Jane Marie", "A" * 51, None, 42],
)
def test_names_reject_invalid_values(raw):
    with pytest.raises(ValueError):
        normalize_name(raw, "First name")


def test_text_helpers_trim_collapse_spaces_and_strip_control_characters():
    assert required_text("  123\tMain\nStreet  ", "Street address", 200) == "123 Main Street"
    assert optional_text("   ", "Apartment", 200) is None
    assert optional_text(None, "Apartment", 200) is None
    with pytest.raises(ValueError):
        required_text("   ", "Street address", 200)
    with pytest.raises(ValueError):
        optional_text("x" * 201, "Apartment", 200)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("03/14/1985", date(1985, 3, 14)),
        ("3/4/1985", date(1985, 3, 4)),
        ("1985-03-14", date(1985, 3, 14)),
        ("02/29/2024", date(2024, 2, 29)),
        (" 12/31/2000 ", date(2000, 12, 31)),
    ],
)
def test_date_of_birth_accepts_mm_dd_yyyy_and_iso(raw, expected):
    assert parse_date_of_birth(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "02/29/2023",  # not a leap year
        "13/01/1990",
        "00/10/1990",
        "03-14-1985",
        "March 14 1985",
        "",
        None,
        (date.today() + timedelta(days=1)).strftime("%m/%d/%Y"),  # future
        (date.today() + timedelta(days=1)).isoformat(),
    ],
)
def test_date_of_birth_rejects_invalid_or_future_dates(raw):
    with pytest.raises(ValueError):
        parse_date_of_birth(raw)


def test_date_of_birth_allows_today():
    assert parse_date_of_birth(date.today().strftime("%m/%d/%Y")) == date.today()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("(202) 555-0147", "2025550147"),
        ("202-555-0147", "2025550147"),
        ("202.555.0147", "2025550147"),
        ("202 555 0147", "2025550147"),
        ("+1 (202) 555-0147", "2025550147"),
        ("1-202-555-0147", "2025550147"),
        ("2025550147", "2025550147"),
        (2025550147, "2025550147"),
    ],
)
def test_phone_normalization(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "555-0147", "20255", "20255501470", "2025550147 ext 5", "abc", "+44 20 7946 0958", "+2 202 555 0147", None, True],
)
def test_phone_rejects_invalid_numbers(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [("CA", "CA"), ("ca", "CA"), ("California", "CA"), ("  new   york ", "NY"), ("District of Columbia", "DC")],
)
def test_state_accepts_abbreviations_and_full_names(raw, expected):
    assert normalize_state(raw) == expected


@pytest.mark.parametrize("raw", ["XX", "C", "Californa", "", None, "12", "Ontario"])
def test_state_rejects_invalid_values(raw):
    with pytest.raises(ValueError):
        normalize_state(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("62704", "62704"),
        ("62704-1234", "62704-1234"),
        ("627041234", "62704-1234"),
        (" 62704 ", "62704"),
    ],
)
def test_zip_normalization(raw, expected):
    assert normalize_zip(raw) == expected


@pytest.mark.parametrize("raw", ["", "6270", "62704-12", "62704 1234", "ABCDE", None, 62704])
def test_zip_rejects_invalid_values(raw):
    with pytest.raises(ValueError):
        normalize_zip(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Male", "Male"),
        ("female", "Female"),
        ("Other", "Other"),
        ("Decline to Answer", "Decline to Answer"),
        ("prefer not to answer", "Decline to Answer"),
        ("non-binary", "Other"),
        ("  female ", "Female"),
    ],
)
def test_sex_normalization(raw, expected):
    assert normalize_sex(raw) == expected


@pytest.mark.parametrize("raw", ["", "Maybe", "M", None, 1])
def test_sex_rejects_invalid_values(raw):
    with pytest.raises(ValueError):
        normalize_sex(raw)


def test_email_is_optional_and_validated():
    assert normalize_email(None) is None
    assert normalize_email("   ") is None
    assert normalize_email(" Jane.Doe@Example.COM ") == "Jane.Doe@example.com"
    with pytest.raises(ValueError):
        normalize_email("not-an-email")
    with pytest.raises(ValueError):
        normalize_email("a" * 250 + "@example.com")


def test_insurance_member_id_is_alphanumeric_only():
    assert normalize_insurance_member_id("  bcb 123 456 ") == "bcb123456"
    assert normalize_insurance_member_id("") is None
    assert normalize_insurance_member_id(None) is None
    with pytest.raises(ValueError):
        normalize_insurance_member_id("BCB-123")
    with pytest.raises(ValueError):
        normalize_insurance_member_id("A" * 65)


def test_preferred_language_defaults_to_english():
    assert normalize_preferred_language(None) == "English"
    assert normalize_preferred_language("  ") == "English"
    assert normalize_preferred_language(" Spanish ") == "Spanish"
    with pytest.raises(ValueError):
        normalize_preferred_language("x" * 51)
