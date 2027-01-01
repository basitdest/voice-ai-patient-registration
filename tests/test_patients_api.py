"""REST API tests: envelope, CRUD, validation, filters, soft delete."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from app.database import SessionLocal
from app.models import Patient

from .conftest import create_patient, valid_patient

# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_patient_returns_201_with_envelope_and_normalized_fields(client):
    response = client.post("/patients", json=valid_patient())
    assert response.status_code == 201

    body = response.json()
    assert set(body) == {"data", "error"}
    assert body["error"] is None

    patient = body["data"]
    uuid.UUID(patient["patient_id"])  # valid UUID
    assert patient["first_name"] == "Jane"
    assert patient["last_name"] == "Doe"
    assert patient["date_of_birth"] == "1985-03-14"
    assert patient["sex"] == "Female"
    assert patient["phone_number"] == "2025550147"
    assert patient["email"] == "jane.doe@example.com"
    assert patient["address_line_1"] == "123 Maple Street"
    assert patient["address_line_2"] == "Apt 4B"
    assert patient["city"] == "Springfield"
    assert patient["state"] == "IL"
    assert patient["zip_code"] == "62704"
    assert patient["insurance_provider"] == "Blue Cross Blue Shield"
    assert patient["insurance_member_id"] == "BCB123456789"
    assert patient["preferred_language"] == "English"
    assert patient["emergency_contact_name"] == "John Doe"
    assert patient["emergency_contact_phone"] == "2025550148"
    assert patient["created_at"].endswith("Z")
    assert patient["updated_at"].endswith("Z")
    assert patient["deleted_at"] is None
    assert response.headers["location"] == f"/patients/{patient['patient_id']}"


def test_create_patient_accepts_only_required_fields(client):
    payload = valid_patient()
    for optional in (
        "email",
        "address_line_2",
        "insurance_provider",
        "insurance_member_id",
        "preferred_language",
        "emergency_contact_name",
        "emergency_contact_phone",
    ):
        payload.pop(optional)

    response = client.post("/patients", json=payload)
    assert response.status_code == 201
    patient = response.json()["data"]
    assert patient["preferred_language"] == "English"
    assert patient["email"] is None
    assert patient["address_line_2"] is None
    assert patient["insurance_provider"] is None
    assert patient["emergency_contact_name"] is None


def test_create_patient_normalizes_formats(client):
    response = client.post(
        "/patients",
        json=valid_patient(
            phone_number="+1 (415) 555-2671",
            state="California",
            zip_code="941071234",
            sex="female",
            date_of_birth="1990-06-01",
            first_name="  Mary-Jane ",
            last_name="O'Connor",
            address_line_1="  500   Market Street ",
            emergency_contact_phone="415.555.2672",
        ),
    )
    assert response.status_code == 201
    patient = response.json()["data"]
    assert patient["phone_number"] == "4155552671"
    assert patient["state"] == "CA"
    assert patient["zip_code"] == "94107-1234"
    assert patient["sex"] == "Female"
    assert patient["date_of_birth"] == "1990-06-01"
    assert patient["first_name"] == "Mary-Jane"
    assert patient["last_name"] == "O'Connor"
    assert patient["address_line_1"] == "500 Market Street"
    assert patient["emergency_contact_phone"] == "4155552672"


def test_create_patient_requires_every_required_field(client):
    payload = valid_patient()
    required = ("first_name", "last_name", "date_of_birth", "sex", "phone_number", "address_line_1", "city", "state", "zip_code")
    for field in required:
        payload.pop(field)

    response = client.post("/patients", json=payload)
    assert response.status_code == 422
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == "validation_error"
    reported = {detail["field"] for detail in body["error"]["details"]}
    assert reported == set(required)
    missing = {d["field"]: d["message"] for d in body["error"]["details"]}
    assert missing["first_name"] == "First name is required."
    assert missing["zip_code"] == "Zip code is required."


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("first_name", "Jane3"),
        ("first_name", ""),
        ("first_name", "A" * 51),
        ("last_name", "Doe-Smith!"),
        ("last_name", 123),
        ("date_of_birth", "13/40/1990"),
        ("date_of_birth", "March 14, 1985"),
        ("date_of_birth", "01/01/2999"),
        ("sex", "Maybe"),
        ("phone_number", "555-0147"),
        ("phone_number", "20255501470"),
        ("phone_number", "not a phone"),
        ("address_line_1", "   "),
        ("address_line_1", "x" * 201),
        ("city", ""),
        ("city", "x" * 101),
        ("state", "XX"),
        ("state", "Californiaa"),
        ("zip_code", "1234"),
        ("zip_code", "12345-12"),
        ("zip_code", "ABCDE"),
        ("email", "not-an-email"),
        ("insurance_provider", "x" * 121),
        ("insurance_member_id", "BCB-123"),
        ("emergency_contact_phone", "555"),
        ("preferred_language", "x" * 51),
    ],
)
def test_create_patient_rejects_invalid_fields_with_field_specific_errors(client, field, bad_value):
    response = client.post("/patients", json=valid_patient(**{field: bad_value}))
    assert response.status_code == 422
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == "validation_error"
    fields = [detail["field"] for detail in body["error"]["details"]]
    assert fields == [field]
    assert body["error"]["details"][0]["message"]


def test_create_patient_rejects_future_date_of_birth(client):
    tomorrow = (date.today() + timedelta(days=1)).strftime("%m/%d/%Y")
    response = client.post("/patients", json=valid_patient(date_of_birth=tomorrow))
    assert response.status_code == 422
    detail = response.json()["error"]["details"][0]
    assert detail["field"] == "date_of_birth"
    assert "future" in detail["message"].lower()


def test_create_patient_rejects_unknown_fields(client):
    response = client.post("/patients", json=valid_patient(ssn="123-45-6789"))
    assert response.status_code == 422
    detail = response.json()["error"]["details"][0]
    assert detail["field"] == "ssn"
    assert "unknown field" in detail["message"].lower()


def test_malformed_json_returns_400_envelope(client):
    response = client.post("/patients", content="{not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert response.json() == {
        "data": None,
        "error": {"code": "bad_request", "message": "Request body is not valid JSON.", "details": []},
    }


def test_missing_body_returns_422_envelope(client):
    response = client.post("/patients")
    assert response.status_code == 422
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def test_get_patient_by_id(client):
    created = create_patient(client)
    response = client.get(f"/patients/{created['patient_id']}")
    assert response.status_code == 200
    assert response.json() == {"data": created, "error": None}


def test_get_patient_not_found(client):
    missing_id = uuid.uuid4()
    response = client.get(f"/patients/{missing_id}")
    assert response.status_code == 404
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == "not_found"
    assert str(missing_id) in body["error"]["message"]


def test_malformed_patient_id_returns_400(client):
    for method, path in (
        ("get", "/patients/not-a-uuid"),
        ("put", "/patients/not-a-uuid"),
        ("delete", "/patients/not-a-uuid"),
        ("get", "/patients/not-a-uuid/calls"),
    ):
        kwargs = {"json": {"city": "Austin"}} if method == "put" else {}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 400, (method, path, response.text)
        assert response.json()["error"]["code"] == "invalid_patient_id"


def test_list_patients_returns_all_active_records(client):
    first = create_patient(client, first_name="Maria", last_name="Alvarez", phone_number="2025550101")
    second = create_patient(client, first_name="James", last_name="O'Brien", phone_number="2025550102")

    response = client.get("/patients")
    assert response.status_code == 200
    body = response.json()
    assert body["error"] is None
    assert body["data"]["count"] == 2
    returned_ids = {patient["patient_id"] for patient in body["data"]["patients"]}
    assert returned_ids == {first["patient_id"], second["patient_id"]}


def test_list_patients_filters(client):
    maria = create_patient(
        client, first_name="Maria", last_name="Alvarez", date_of_birth="04/12/1988", phone_number="(202) 555-0147"
    )
    james = create_patient(
        client, first_name="James", last_name="Alvarez", date_of_birth="11/03/1975", phone_number="2025550162"
    )
    other = create_patient(client, first_name="Priya", last_name="Patel", date_of_birth="04/12/1988", phone_number="2025550188")

    def ids_for(**params: str) -> set[str]:
        response = client.get("/patients", params=params)
        assert response.status_code == 200, response.text
        return {patient["patient_id"] for patient in response.json()["data"]["patients"]}

    # Last name is case-insensitive and exact.
    assert ids_for(last_name="alvarez") == {maria["patient_id"], james["patient_id"]}
    assert ids_for(last_name="Alvarez") == {maria["patient_id"], james["patient_id"]}
    assert ids_for(last_name="Alv") == set()

    # Date of birth accepts MM/DD/YYYY and ISO.
    assert ids_for(date_of_birth="04/12/1988") == {maria["patient_id"], other["patient_id"]}
    assert ids_for(date_of_birth="1988-04-12") == {maria["patient_id"], other["patient_id"]}

    # Phone accepts formatting.
    assert ids_for(phone_number="(202) 555-0147") == {maria["patient_id"]}
    assert ids_for(phone_number="2025550162") == {james["patient_id"]}

    # Combined filters narrow the result.
    assert ids_for(last_name="Alvarez", date_of_birth="04/12/1988") == {maria["patient_id"]}
    assert ids_for(last_name="Alvarez", phone_number="2025550188") == set()

    # Empty filter values are ignored.
    assert ids_for(last_name="", date_of_birth="", phone_number="") == {
        maria["patient_id"],
        james["patient_id"],
        other["patient_id"],
    }
    assert ids_for(last_name="Nobody") == set()


def test_list_patients_rejects_invalid_filters(client):
    response = client.get("/patients?date_of_birth=not-a-date")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_filter"
    assert response.json()["error"]["details"][0]["field"] == "date_of_birth"

    response = client.get("/patients?phone_number=123")
    assert response.status_code == 400
    assert response.json()["error"]["details"][0]["field"] == "phone_number"


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


def test_put_patient_partially_updates_record(client):
    created = create_patient(client)
    response = client.put(
        f"/patients/{created['patient_id']}",
        json={"city": "Chicago", "zip_code": "60601", "email": "jane.new@example.com"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["error"] is None

    updated = body["data"]
    assert updated["city"] == "Chicago"
    assert updated["zip_code"] == "60601"
    assert updated["email"] == "jane.new@example.com"
    # Untouched fields survive.
    assert updated["first_name"] == "Jane"
    assert updated["address_line_1"] == "123 Maple Street"
    assert updated["insurance_provider"] == "Blue Cross Blue Shield"
    assert updated["patient_id"] == created["patient_id"]
    assert updated["created_at"] == created["created_at"]
    assert updated["updated_at"] >= created["updated_at"]

    # The change is persisted.
    fetched = client.get(f"/patients/{created['patient_id']}").json()["data"]
    assert fetched == updated


def test_put_patient_can_clear_an_optional_field(client):
    created = create_patient(client)
    response = client.put(f"/patients/{created['patient_id']}", json={"email": None, "address_line_2": "  "})
    assert response.status_code == 200
    assert response.json()["data"]["email"] is None
    assert response.json()["data"]["address_line_2"] is None


def test_put_patient_rejects_invalid_update_and_keeps_old_value(client):
    created = create_patient(client)
    response = client.put(f"/patients/{created['patient_id']}", json={"phone_number": "555-0147", "city": "Chicago"})
    assert response.status_code == 422
    body = response.json()
    assert body["data"] is None
    assert body["error"]["code"] == "validation_error"
    assert [detail["field"] for detail in body["error"]["details"]] == ["phone_number"]

    # Nothing was saved, including the valid city change in the same request.
    fetched = client.get(f"/patients/{created['patient_id']}").json()["data"]
    assert fetched["city"] == "Springfield"
    assert fetched["phone_number"] == "2025550147"


def test_put_patient_rejects_null_required_field(client):
    created = create_patient(client)
    response = client.put(f"/patients/{created['patient_id']}", json={"first_name": None})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"][0]["field"] == "first_name"
    assert "required" in body["error"]["details"][0]["message"].lower()

    # preferred_language is optional with a default, so null resets it to English.
    response = client.put(f"/patients/{created['patient_id']}", json={"preferred_language": None})
    assert response.status_code == 200
    assert response.json()["data"]["preferred_language"] == "English"


def test_put_patient_rejects_empty_body_and_unknown_fields(client):
    created = create_patient(client)

    response = client.put(f"/patients/{created['patient_id']}", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"

    response = client.put(f"/patients/{created['patient_id']}", json={"nickname": "Janie"})
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "nickname"


def test_put_patient_not_found(client):
    response = client.put(f"/patients/{uuid.uuid4()}", json={"city": "Chicago"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# Soft delete
# ---------------------------------------------------------------------------


def test_delete_patient_soft_deletes_and_hides_record(client):
    created = create_patient(client)
    patient_id = created["patient_id"]

    response = client.delete(f"/patients/{patient_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["error"] is None
    assert body["data"]["patient_id"] == patient_id
    assert body["data"]["deleted_at"] is not None
    assert body["data"]["deleted_at"].endswith("Z")

    # Hidden from every read endpoint.
    assert client.get(f"/patients/{patient_id}").status_code == 404
    assert client.get(f"/patients/{patient_id}/calls").status_code == 404
    assert client.get("/patients").json()["data"]["count"] == 0
    assert client.get("/patients?phone_number=2025550147").json()["data"]["count"] == 0
    assert client.put(f"/patients/{patient_id}", json={"city": "Chicago"}).status_code == 404
    assert client.delete(f"/patients/{patient_id}").status_code == 404

    # The row is still in the database (soft delete, never a hard delete).
    with SessionLocal() as db:
        row = db.get(Patient, uuid.UUID(patient_id))
        assert row is not None
        assert row.deleted_at is not None
        assert row.first_name == "Jane"


# ---------------------------------------------------------------------------
# Misc endpoints
# ---------------------------------------------------------------------------


def test_health_uses_envelope(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["error"] is None
    assert body["data"]["status"] == "ok"


def test_dashboard_and_static_assets_are_served(client):
    page = client.get("/dashboard")
    assert page.status_code == 200
    assert "Patient Registrations" in page.text
    assert client.get("/static/dashboard.js").status_code == 200
    assert client.get("/static/dashboard.css").status_code == 200

    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307)
    assert root.headers["location"] == "/dashboard"


def test_openapi_docs_are_available(client):
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_unknown_route_uses_error_envelope(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json()["data"] is None
    assert response.json()["error"]["code"] == "not_found"
