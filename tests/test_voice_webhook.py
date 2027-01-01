"""Vapi webhook tests using payloads shaped like real Vapi server messages."""

from __future__ import annotations

import json
import uuid

from app import services
from app.database import SessionLocal
from app.models import CallLog

from .conftest import WEBHOOK_HEADERS, create_patient, webhook

REGISTRATION = {
    "first_name": "Jane",
    "last_name": "Doe",
    "date_of_birth": "03/14/1985",
    "sex": "Female",
    "phone_number": "(202) 555-0147",
    "email": "jane.doe@example.com",
    "address_line_1": "123 Maple Street",
    "address_line_2": "Apt 4B",
    "city": "Springfield",
    "state": "Illinois",
    "zip_code": "62704",
    "insurance_provider": "Blue Cross Blue Shield",
    "insurance_member_id": "BCB123456789",
    "emergency_contact_name": "John Doe",
    "emergency_contact_phone": "202-555-0148",
}


def tool_call(tool_call_id: str, name: str, arguments) -> dict:
    return {"id": tool_call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def tool_calls_message(*calls: dict, call_id: str = "call-1", caller: str | None = "+12025550147") -> dict:
    message = {"type": "tool-calls", "call": {"id": call_id}, "toolCallList": list(calls)}
    if caller is not None:
        message["customer"] = {"number": caller}
    return message


def end_of_call_message(
    call_id: str = "call-1",
    transcript: str = "AI: Thanks for calling.\nUser: I'd like to register.",
    summary: str | None = "Jane Doe registered as a new patient.",
) -> dict:
    return {
        "type": "end-of-call-report",
        "endedReason": "assistant-ended-call",
        "startedAt": "2026-12-01T10:00:00.000Z",
        "endedAt": "2026-12-01T10:04:00.000Z",
        "artifact": {
            "transcript": transcript,
            "recordingUrl": "https://storage.example.com/calls/call-1.mp3",
            "messages": [],
        },
        "analysis": {"summary": summary},
        "call": {"id": call_id, "type": "inboundPhoneCall", "status": "ended"},
        "customer": {"number": "+12025550147"},
    }


def tool_result(response) -> dict:
    """Validate the Vapi response shape and decode the single tool result."""
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"results"}
    assert len(body["results"]) == 1
    entry = body["results"][0]
    assert set(entry) == {"toolCallId", "result"}
    # Vapi requires a flat, single-line string.
    assert isinstance(entry["result"], str)
    assert "\n" not in entry["result"]
    return json.loads(entry["result"])


# ---------------------------------------------------------------------------
# Authentication and envelope
# ---------------------------------------------------------------------------


def test_webhook_rejects_missing_or_wrong_secret(client):
    message = tool_calls_message(tool_call("tc-1", "lookup_patient", {"phone_number": "2025550147"}))

    missing = webhook(client, message, headers={})
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "unauthorized"

    wrong = webhook(client, message, headers={"X-Webhook-Secret": "nope"})
    assert wrong.status_code == 401
    assert wrong.json()["data"] is None

    ok = webhook(client, message)
    assert ok.status_code == 200


def test_webhook_rejects_invalid_json_and_missing_message(client):
    response = client.post(
        "/voice/vapi", content="{oops", headers={**WEBHOOK_HEADERS, "Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"

    response = client.post("/voice/vapi", json={"not_message": {}}, headers=WEBHOOK_HEADERS)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_unknown_message_types_are_acknowledged(client):
    for message in (
        {"type": "status-update", "status": "in-progress", "call": {"id": "call-1"}},
        {"type": "conversation-update", "call": {"id": "call-1"}},
        {"type": "something-new"},
        {},
    ):
        response = webhook(client, message)
        assert response.status_code == 200
        assert response.json() == {"status": "received"}


# ---------------------------------------------------------------------------
# lookup_patient
# ---------------------------------------------------------------------------


def test_lookup_patient_not_found(client):
    response = webhook(client, tool_calls_message(tool_call("tc-1", "lookup_patient", {"phone_number": "(202) 555-0147"})))
    assert response.json()["results"][0]["toolCallId"] == "tc-1"
    assert tool_result(response) == {"ok": True, "found": False}


def test_lookup_patient_found_returns_compact_patient(client):
    existing = create_patient(
        client,
        first_name="Maria",
        last_name="Alvarez",
        phone_number="(202) 555-0147",
        email=None,
        address_line_2=None,
        insurance_provider=None,
        insurance_member_id=None,
        emergency_contact_name=None,
        emergency_contact_phone=None,
    )

    # Arguments arrive as a JSON string here, which Vapi sometimes does.
    arguments = json.dumps({"phone_number": "+1 202-555-0147"})
    response = webhook(client, tool_calls_message(tool_call("tc-1", "lookup_patient", arguments)))
    result = tool_result(response)

    assert result["ok"] is True
    assert result["found"] is True
    assert result["patient"]["patient_id"] == existing["patient_id"]
    assert result["patient"]["first_name"] == "Maria"
    assert result["patient"]["last_name"] == "Alvarez"
    assert result["patient"]["date_of_birth"] == "1985-03-14"
    assert result["patient"]["state"] == "IL"
    # Optional fields the caller left out are omitted to keep the payload small.
    assert "insurance_provider" not in result["patient"]
    assert "created_at" not in result["patient"]
    assert "deleted_at" not in result["patient"]


def test_lookup_patient_ignores_soft_deleted_records(client):
    created = create_patient(client, first_name="Maria", last_name="Alvarez")
    assert client.delete(f"/patients/{created['patient_id']}").status_code == 200

    response = webhook(client, tool_calls_message(tool_call("tc-1", "lookup_patient", {"phone_number": "2025550147"})))
    assert tool_result(response) == {"ok": True, "found": False}


def test_lookup_patient_invalid_phone(client):
    response = webhook(client, tool_calls_message(tool_call("tc-1", "lookup_patient", {"phone_number": "555-0147"})))
    result = tool_result(response)
    assert result["ok"] is False
    assert result["found"] is False
    assert result["error"] == "invalid_phone_number"
    assert "10-digit" in result["message"]


# ---------------------------------------------------------------------------
# save_patient
# ---------------------------------------------------------------------------


def test_save_patient_creates_record_with_object_arguments(client):
    arguments = {"mode": "create", **REGISTRATION}
    response = webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", arguments), caller="+12025550147"))
    result = tool_result(response)

    assert result["ok"] is True
    assert result["mode"] == "create"
    assert result["message"] == "Patient registered successfully."
    patient = result["patient"]
    uuid.UUID(patient["patient_id"])
    assert patient["first_name"] == "Jane"
    assert patient["last_name"] == "Doe"
    assert patient["date_of_birth"] == "1985-03-14"
    assert patient["phone_number"] == "2025550147"
    assert patient["state"] == "IL"
    assert patient["zip_code"] == "62704"
    assert patient["emergency_contact_phone"] == "2025550148"
    assert patient["preferred_language"] == "English"  # default applied

    # The record is visible through the REST API and persisted in the database.
    fetched = client.get(f"/patients/{patient['patient_id']}").json()["data"]
    assert fetched["email"] == "jane.doe@example.com"
    assert fetched["created_at"].endswith("Z")
    listed = client.get("/patients", params={"phone_number": "2025550147"}).json()["data"]
    assert listed["count"] == 1

    # The call is linked to the patient it registered.
    calls = client.get(f"/patients/{patient['patient_id']}/calls").json()["data"]
    assert calls["count"] == 1
    assert calls["calls"][0]["call_id"] == "call-1"
    assert calls["calls"][0]["caller_number"] == "2025550147"


def test_save_patient_accepts_json_string_arguments_and_minimal_required_fields(client):
    arguments = json.dumps(
        {
            "mode": "create",
            "first_name": "Maria",
            "last_name": "Alvarez",
            "date_of_birth": "4/12/1988",
            "sex": "Female",
            "phone_number": "2025550147",
            "address_line_1": "742 Evergreen Terrace",
            "city": "Springfield",
            "state": "IL",
            "zip_code": "62704",
        }
    )
    response = webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", arguments)))
    result = tool_result(response)
    assert result["ok"] is True

    # Optional details were not provided; nothing was invented for them.
    stored = client.get(f"/patients/{result['patient']['patient_id']}").json()["data"]
    assert stored["email"] is None
    assert stored["insurance_provider"] is None
    assert stored["emergency_contact_name"] is None
    assert stored["preferred_language"] == "English"


def test_save_patient_returns_field_specific_errors_and_succeeds_after_correction(client):
    bad = {
        "mode": "create",
        **REGISTRATION,
        "last_name": "Doe3",
        "date_of_birth": "02/30/1990",
        "phone_number": "555-0147",
        "state": "XX",
    }
    first = tool_result(webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", bad))))
    assert first["ok"] is False
    assert first["error"] == "validation_error"
    reported = {detail["field"]: detail["message"] for detail in first["errors"]}
    assert set(reported) == {"last_name", "date_of_birth", "phone_number", "state"}
    assert "Date of birth" in reported["date_of_birth"]
    assert "10-digit" in reported["phone_number"]

    # Nothing was saved.
    assert client.get("/patients").json()["data"]["count"] == 0

    # The caller fixes only the flagged fields; the corrected payload saves.
    corrected = {**bad, "last_name": "Doe", "date_of_birth": "03/14/1985", "phone_number": "2025550147", "state": "IL"}
    second = tool_result(webhook(client, tool_calls_message(tool_call("tc-2", "save_patient", corrected))))
    assert second["ok"] is True
    assert client.get("/patients").json()["data"]["count"] == 1


def test_save_patient_reports_missing_required_fields_and_bad_mode(client):
    response = webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", {"mode": "create", "first_name": "Jane"})))
    result = tool_result(response)
    assert result["ok"] is False
    assert result["error"] == "validation_error"
    missing = {detail["field"] for detail in result["errors"]}
    assert {
        "last_name",
        "date_of_birth",
        "sex",
        "phone_number",
        "address_line_1",
        "city",
        "state",
        "zip_code",
    } <= missing

    response = webhook(client, tool_calls_message(tool_call("tc-2", "save_patient", {"mode": "upsert", **REGISTRATION})))
    result = tool_result(response)
    assert result["ok"] is False
    assert result["error"] == "validation_error"
    assert result["errors"][0]["field"] == "mode"

    response = webhook(client, tool_calls_message(tool_call("tc-3", "save_patient", {})))
    assert tool_result(response)["ok"] is False


def test_save_patient_update_changes_only_provided_fields(client):
    created = create_patient(client)
    arguments = {
        "mode": "update",
        "patient_id": created["patient_id"],
        "first_name": "Jane",
        "last_name": "Doe",
        "date_of_birth": "03/14/1985",
        "sex": "Female",
        "phone_number": "2025550147",
        "email": "jane.doe@example.com",
        "address_line_1": "456 Oak Avenue",
        "city": "Chicago",
        "state": "IL",
        "zip_code": "60601",
        "preferred_language": "Spanish",
    }
    message = tool_calls_message(tool_call("tc-1", "save_patient", arguments), call_id="call-2")
    result = tool_result(webhook(client, message))

    assert result["ok"] is True
    assert result["mode"] == "update"
    assert result["message"] == "Patient record updated successfully."

    fetched = client.get(f"/patients/{created['patient_id']}").json()["data"]
    assert fetched["address_line_1"] == "456 Oak Avenue"
    assert fetched["city"] == "Chicago"
    assert fetched["zip_code"] == "60601"
    assert fetched["preferred_language"] == "Spanish"
    # Fields the caller did not mention keep their stored values.
    assert fetched["address_line_2"] == "Apt 4B"
    assert fetched["insurance_provider"] == "Blue Cross Blue Shield"
    assert fetched["emergency_contact_name"] == "John Doe"
    assert fetched["created_at"] == created["created_at"]

    # The update call is linked as well.
    calls = client.get(f"/patients/{created['patient_id']}/calls").json()["data"]
    assert [call["call_id"] for call in calls["calls"]] == ["call-2"]


def test_save_patient_update_ignores_null_fields_instead_of_wiping_data(client):
    created = create_patient(client)
    arguments = {
        "mode": "update",
        "patient_id": created["patient_id"],
        "phone_number": None,
        "first_name": None,
        "city": "Chicago",
    }
    result = tool_result(webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", arguments))))
    # Nulls are ignored so a missing slot in the LLM's arguments never wipes data.
    assert result["ok"] is True
    fetched = client.get(f"/patients/{created['patient_id']}").json()["data"]
    assert fetched["phone_number"] == "2025550147"
    assert fetched["first_name"] == "Jane"
    assert fetched["city"] == "Chicago"

    # An update that contains only nulls changes nothing and says so.
    empty = {"mode": "update", "patient_id": created["patient_id"], "city": None, "email": None}
    result = tool_result(webhook(client, tool_calls_message(tool_call("tc-2", "save_patient", empty))))
    assert result["ok"] is False
    assert result["error"] == "validation_error"
    assert result["errors"][0]["field"] == "body"
    assert client.get(f"/patients/{created['patient_id']}").json()["data"] == fetched


def test_save_patient_update_validation_error_keeps_record_unchanged(client):
    created = create_patient(client)
    arguments = {"mode": "update", "patient_id": created["patient_id"], "email": "not-an-email", "city": "Chicago"}
    result = tool_result(webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", arguments))))
    assert result["ok"] is False
    assert result["error"] == "validation_error"
    assert [detail["field"] for detail in result["errors"]] == ["email"]

    fetched = client.get(f"/patients/{created['patient_id']}").json()["data"]
    assert fetched["email"] == "jane.doe@example.com"
    assert fetched["city"] == "Springfield"


def test_save_patient_update_with_unknown_or_malformed_patient_id(client):
    for raw_id in ("not-a-uuid", str(uuid.uuid4()), None):
        arguments = {"mode": "update", "patient_id": raw_id, "city": "Chicago"}
        result = tool_result(webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", arguments))))
        assert result["ok"] is False
        assert result["error"] == "patient_not_found"
        assert result["message"]


def test_save_patient_database_failure_returns_server_error_with_http_200(client, monkeypatch):
    def boom(*_args, **_kwargs):
        raise services.ServiceError("The patient record could not be saved right now.")

    monkeypatch.setattr(services, "create_patient", boom)

    response = webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", {"mode": "create", **REGISTRATION})))
    result = tool_result(response)

    assert response.status_code == 200
    assert result["ok"] is False
    assert result["error"] == "server_error"
    assert "try again" in result["message"].lower()
    assert client.get("/patients").json()["data"]["count"] == 0


# ---------------------------------------------------------------------------
# Multiple calls, bad arguments, unknown tools
# ---------------------------------------------------------------------------


def test_multiple_tool_calls_in_one_request_are_all_answered(client):
    create_patient(client, first_name="Maria", last_name="Alvarez", phone_number="2025550147")
    message = tool_calls_message(
        tool_call("tc-lookup", "lookup_patient", {"phone_number": "2025550147"}),
        tool_call("tc-save", "save_patient", {"mode": "create", **REGISTRATION, "first_name": "Jane"}),
    )
    response = webhook(client, message)
    assert response.status_code == 200
    results = response.json()["results"]
    assert [entry["toolCallId"] for entry in results] == ["tc-lookup", "tc-save"]

    lookup = json.loads(results[0]["result"])
    save = json.loads(results[1]["result"])
    assert lookup["found"] is True
    assert lookup["patient"]["first_name"] == "Maria"
    assert save["ok"] is True
    assert save["patient"]["first_name"] == "Jane"


def test_empty_tool_call_list_returns_empty_results(client):
    response = webhook(client, tool_calls_message())
    assert response.status_code == 200
    assert response.json() == {"results": []}


def test_unknown_tool_and_unreadable_arguments_are_handled(client):
    unknown = tool_result(webhook(client, tool_calls_message(tool_call("tc-1", "delete_everything", {}))))
    assert unknown["ok"] is False
    assert unknown["error"] == "unknown_tool"

    bad_json = tool_result(webhook(client, tool_calls_message(tool_call("tc-2", "save_patient", "{not json"))))
    assert bad_json["ok"] is False
    assert bad_json["error"] == "invalid_arguments"

    not_an_object = tool_result(webhook(client, tool_calls_message(tool_call("tc-3", "lookup_patient", "[1, 2]"))))
    assert not_an_object["ok"] is False
    assert not_an_object["error"] == "invalid_arguments"


# ---------------------------------------------------------------------------
# end-of-call-report
# ---------------------------------------------------------------------------


def test_end_of_call_report_stores_transcript_and_summary(client):
    saved = tool_result(
        webhook(client, tool_calls_message(tool_call("tc-1", "save_patient", {"mode": "create", **REGISTRATION})))
    )
    patient_id = saved["patient"]["patient_id"]

    response = webhook(client, end_of_call_message())
    assert response.status_code == 200

    calls = client.get(f"/patients/{patient_id}/calls").json()["data"]
    assert calls["count"] == 1
    call = calls["calls"][0]
    assert call["call_id"] == "call-1"
    assert call["patient_id"] == patient_id
    assert call["transcript"] == "AI: Thanks for calling.\nUser: I'd like to register."
    assert call["summary"] == "Jane Doe registered as a new patient."
    assert call["recording_url"] == "https://storage.example.com/calls/call-1.mp3"
    assert call["ended_reason"] == "assistant-ended-call"
    assert call["caller_number"] == "2025550147"
    assert call["started_at"] == "2026-12-01T10:00:00Z"
    assert call["ended_at"] == "2026-12-01T10:04:00Z"


def test_end_of_call_report_is_idempotent_by_call_id(client):
    created = create_patient(client)

    assert webhook(client, end_of_call_message(transcript="first version")).status_code == 200
    assert webhook(client, end_of_call_message(transcript="second version", summary="Updated summary.")).status_code == 200
    # A report without a summary must not erase the summary that was stored.
    report = end_of_call_message(transcript="third version")
    report.pop("analysis")
    assert webhook(client, report).status_code == 200

    with SessionLocal() as db:
        calls = db.query(CallLog).all()
        assert len(calls) == 1
        assert calls[0].vapi_call_id == "call-1"
        assert calls[0].transcript == "third version"
        assert calls[0].summary == "Updated summary."
        assert calls[0].patient_id is None  # no tool call linked this call

    # The patient can still be fetched normally.
    assert client.get(f"/patients/{created['patient_id']}").status_code == 200


def test_end_of_call_report_for_unlinked_call_is_stored(client):
    response = webhook(client, end_of_call_message(call_id="call-without-registration"))
    assert response.status_code == 200

    with SessionLocal() as db:
        row = db.get(CallLog, "call-without-registration")
        assert row is not None
        assert row.patient_id is None
        assert row.transcript


def test_end_of_call_report_without_call_id_is_ignored(client):
    report = end_of_call_message()
    report.pop("call")
    response = webhook(client, report)
    assert response.status_code == 200

    with SessionLocal() as db:
        assert db.query(CallLog).count() == 0


def test_end_of_call_report_storage_failure_still_acknowledges(client, monkeypatch):
    from app import call_logs

    def boom(*_args, **_kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(call_logs, "save_call_report", boom)
    response = webhook(client, end_of_call_message())
    assert response.status_code == 200
    assert response.json() == {"status": "received"}


def test_calls_endpoint_returns_404_for_unknown_patient(client):
    response = client.get(f"/patients/{uuid.uuid4()}/calls")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
