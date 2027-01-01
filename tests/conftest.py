"""Shared pytest fixtures.

Environment variables are set before the app is imported so tests run against
a throwaway SQLite file with a known webhook secret and no demo data.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP_DIR = Path(tempfile.mkdtemp(prefix="patient-intake-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}"
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["VOICE_WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["PUBLIC_BASE_URL"] = "https://clinic.example.com"
os.environ["CLINIC_NAME"] = "Test Clinic"
os.environ.pop("VAPI_API_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

WEBHOOK_SECRET = "test-webhook-secret"
WEBHOOK_HEADERS = {"X-Webhook-Secret": WEBHOOK_SECRET}


@pytest.fixture()
def client():
    """A TestClient with an empty database for every test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


def valid_patient(**overrides) -> dict:
    """A complete, valid patient payload that tests can tweak."""
    payload = {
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
    payload.update(overrides)
    return payload


def create_patient(client: TestClient, **overrides) -> dict:
    """Create a patient through the REST API and return the stored record."""
    response = client.post("/patients", json=valid_patient(**overrides))
    assert response.status_code == 201, response.text
    return response.json()["data"]


def webhook(client: TestClient, message: dict, headers: dict | None = None):
    """POST a Vapi-style server message to the webhook."""
    return client.post("/voice/vapi", json={"message": message}, headers=WEBHOOK_HEADERS if headers is None else headers)
