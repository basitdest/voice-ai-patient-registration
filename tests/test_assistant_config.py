"""Tests for the Vapi assistant payload, system prompt and provisioning helpers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from app.config import Settings
from app.schemas import ALL_PATIENT_FIELDS
from app.voice.assistant_config import build_assistant_payload
from app.voice.prompt import build_first_message, build_system_prompt

ROOT = Path(__file__).resolve().parent.parent


def make_settings(**overrides) -> Settings:
    values = {
        "public_base_url": "https://clinic.example.com/",
        "clinic_name": "Test Clinic",
        "voice_webhook_secret": "s3cret",
        "vapi_api_key": "",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def tools_by_name(payload: dict) -> dict:
    tools = {}
    for tool in payload["model"]["tools"]:
        name = tool.get("function", {}).get("name") or tool.get("type")
        tools[name] = tool
    return tools


# ---------------------------------------------------------------------------
# Assistant payload
# ---------------------------------------------------------------------------


def test_payload_points_vapi_at_the_webhook_with_secret_header():
    payload = build_assistant_payload(make_settings())
    assert payload["server"] == {
        "url": "https://clinic.example.com/voice/vapi",
        "timeoutSeconds": 20,
        "headers": {"X-Webhook-Secret": "s3cret"},
    }


def test_payload_omits_secret_header_when_no_secret_is_configured():
    payload = build_assistant_payload(make_settings(voice_webhook_secret=""))
    assert "headers" not in payload["server"]


def test_payload_subscribes_to_tool_calls_and_end_of_call_report():
    payload = build_assistant_payload(make_settings())
    assert "tool-calls" in payload["serverMessages"]
    assert "end-of-call-report" in payload["serverMessages"]


def test_payload_model_voice_and_transcriber_defaults():
    payload = build_assistant_payload(make_settings())
    model = payload["model"]
    assert model["provider"] == "openai"
    assert model["model"] == "gpt-6-luna"
    assert model["reasoningEffort"] == "none"
    assert model["messages"][0]["role"] == "system"
    assert "Test Clinic" in model["messages"][0]["content"]

    assert payload["voice"] == {"provider": "vapi", "voiceId": "Clara", "version": 2, "language": "auto"}
    assert payload["transcriber"] == {"provider": "deepgram", "model": "nova-3", "language": "multi"}
    assert payload["firstMessage"] == build_first_message("Test Clinic")
    assert payload["firstMessageMode"] == "assistant-speaks-first"
    assert payload["analysisPlan"] == {"summaryPlan": {"enabled": True}}


def test_reasoning_effort_is_omitted_when_blank():
    payload = build_assistant_payload(make_settings(vapi_reasoning_effort="", vapi_model="gpt-4.1"))
    assert "reasoningEffort" not in payload["model"]
    assert payload["model"]["model"] == "gpt-4.1"


def test_payload_is_json_serializable():
    payload = build_assistant_payload(make_settings())
    encoded = json.dumps(payload)
    assert json.loads(encoded)["model"]["tools"]


def test_tools_include_lookup_save_and_hang_up():
    payload = build_assistant_payload(make_settings())
    tools = tools_by_name(payload)
    assert set(tools) == {"lookup_patient", "save_patient", "endCall"}

    lookup = tools["lookup_patient"]
    assert lookup["type"] == "function"
    assert lookup["async"] is False
    assert lookup["messages"] == [{"type": "request-start", "content": ""}]
    assert lookup["function"]["parameters"]["required"] == ["phone_number"]

    save = tools["save_patient"]
    assert save["type"] == "function"
    assert save["async"] is False
    assert save["messages"] == [{"type": "request-start", "content": ""}]
    assert save["function"]["parameters"]["required"] == ["mode"]
    properties = save["function"]["parameters"]["properties"]
    # Every patient field can be sent by the LLM, plus the mode/patient_id controls.
    assert set(ALL_PATIENT_FIELDS) <= set(properties)
    assert properties["mode"]["enum"] == ["create", "update"]
    assert properties["sex"]["enum"] == ["Male", "Female", "Other", "Decline to Answer"]
    assert "server" not in lookup and "server" not in save  # uses the assistant-level server URL


def test_hang_up_tool_has_english_and_spanish_goodbyes():
    payload = build_assistant_payload(make_settings())
    hang_up = tools_by_name(payload)["endCall"]
    assert hang_up["type"] == "endCall"
    # Vapi rejects a top-level description on the built-in endCall tool.
    assert set(hang_up) == {"type", "messages"}
    message = hang_up["messages"][0]
    assert message["type"] == "request-start"
    variants = {item["language"]: item["text"] for item in message["contents"]}
    assert "Test Clinic" in variants["en"] and "Goodbye" in variants["en"]
    assert "Test Clinic" in variants["es"] and "Adiós" in variants["es"]


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------


def test_system_prompt_covers_the_required_conversation_rules():
    prompt = build_system_prompt("Test Clinic")
    assert "Test Clinic" in prompt
    # Confirmation before saving
    assert "Does all of that sound correct?" in prompt
    # Graceful completion wording
    assert "You're all set, Jane." in prompt
    # Optional fields are offered together, not interrogated one by one
    assert "I can also add your insurance information, an emergency contact, and your preferred language." in prompt
    # Tools and caller ID
    assert "lookup_patient" in prompt and "save_patient" in prompt and "endCall" in prompt
    assert "{{customer.number}}" in prompt
    # Edge cases from the brief
    assert "start over" in prompt
    assert "Hablo español" in prompt
    assert "911" in prompt
    # The goodbye belongs to the endCall tool, not the prompt
    assert "do not say goodbye yourself" in prompt.lower()
    assert "goodbye." not in prompt.lower().replace("do not say goodbye yourself", "")


def test_first_message_introduces_clinic_and_asks_for_name():
    message = build_first_message("Test Clinic")
    assert message.startswith("Hi, thanks for calling Test Clinic!")
    assert "Clara" in message
    assert "first and last name" in message


# ---------------------------------------------------------------------------
# Provisioning script helpers
# ---------------------------------------------------------------------------


def load_provision_module():
    path = ROOT / "scripts" / "provision_vapi.py"
    spec = importlib.util.spec_from_file_location("provision_vapi_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_upsert_env_file_replaces_values_and_keeps_other_lines(tmp_path):
    module = load_provision_module()
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# local settings\nVAPI_API_KEY=abc123\nVAPI_ASSISTANT_ID=\nOTHER=1\n",
        encoding="utf-8",
    )

    module.upsert_env_file(env_file, {"VAPI_ASSISTANT_ID": "asst_1", "VAPI_PHONE_NUMBER_ID": "ph_1"})
    text = env_file.read_text(encoding="utf-8")
    assert "# local settings" in text
    assert "VAPI_API_KEY=abc123" in text
    assert "OTHER=1" in text
    assert text.count("VAPI_ASSISTANT_ID=") == 1
    assert "VAPI_ASSISTANT_ID=asst_1" in text
    assert "VAPI_PHONE_NUMBER_ID=ph_1" in text

    # Running again updates in place instead of appending duplicates.
    module.upsert_env_file(env_file, {"VAPI_ASSISTANT_ID": "asst_2", "VAPI_PHONE_NUMBER_ID": "ph_1"})
    text = env_file.read_text(encoding="utf-8")
    assert text.count("VAPI_ASSISTANT_ID=") == 1
    assert text.count("VAPI_PHONE_NUMBER_ID=") == 1
    assert "asst_2" in text and "asst_1" not in text


def test_upsert_env_file_creates_the_file_when_missing(tmp_path):
    module = load_provision_module()
    env_file = tmp_path / ".env"
    module.upsert_env_file(env_file, {"VAPI_ASSISTANT_ID": "asst_1"})
    assert env_file.read_text(encoding="utf-8") == "VAPI_ASSISTANT_ID=asst_1\n"


def test_provision_dry_run_prints_the_payload_without_network(tmp_path, capsys, monkeypatch):
    module = load_provision_module()
    # Point ROOT and the working directory at an empty folder so a developer's
    # local .env (with real keys) is never read by these tests.
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VAPI_API_KEY", raising=False)

    assert module.main(["--dry-run"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["model"]["provider"] == "openai"
    assert {tool["type"] for tool in payload["model"]["tools"]} == {"function", "endCall"}


def test_provision_refuses_to_run_without_api_key(tmp_path, capsys, monkeypatch):
    module = load_provision_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VAPI_API_KEY", raising=False)

    assert module.main([]) == 1
    assert "VAPI_API_KEY" in capsys.readouterr().err


def test_provision_refuses_non_https_public_url(tmp_path, capsys, monkeypatch):
    module = load_provision_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VAPI_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")

    assert module.main([]) == 1
    assert "https" in capsys.readouterr().err.lower()


class FakeVapiClient:
    """Records requests and answers like the Vapi API for the provisioning flow."""

    def __init__(self, responses):
        self.responses = responses
        self.calls: list[tuple[str, str, dict | None]] = []

    def request(self, method: str, path: str, payload=None):
        self.calls.append((method, path, payload))
        key = (method, path)
        if key not in self.responses:
            raise AssertionError(f"Unexpected Vapi request: {method} {path}")
        return self.responses[key]


def test_provision_creates_assistant_and_number_then_saves_ids(tmp_path, monkeypatch, capsys):
    module = load_provision_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text("VAPI_ASSISTANT_ID=\nVAPI_PHONE_NUMBER_ID=\nOTHER=1\n", encoding="utf-8")
    monkeypatch.setenv("VAPI_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://clinic.example.com")
    monkeypatch.setenv("VAPI_AREA_CODE", "any")
    monkeypatch.delenv("VAPI_ASSISTANT_ID", raising=False)
    monkeypatch.delenv("VAPI_PHONE_NUMBER_ID", raising=False)

    fake = FakeVapiClient(
        {
            ("POST", "/assistant"): {"id": "asst_new"},
            ("POST", "/phone-number"): {"id": "ph_new", "number": "+12025550100"},
        }
    )
    monkeypatch.setattr(module, "VapiClient", lambda api_key: fake)

    assert module.main([]) == 0

    assert [(method, path) for method, path, _ in fake.calls] == [("POST", "/assistant"), ("POST", "/phone-number")]
    phone_request = fake.calls[1][2]
    assert phone_request["provider"] == "vapi"
    assert phone_request["numberDesiredAreaCode"] == "any"
    assert phone_request["assistantId"] == "asst_new"

    saved = env_file.read_text(encoding="utf-8")
    assert "VAPI_ASSISTANT_ID=asst_new" in saved
    assert "VAPI_PHONE_NUMBER_ID=ph_new" in saved
    assert "OTHER=1" in saved
    assert saved.count("VAPI_ASSISTANT_ID=") == 1

    out = capsys.readouterr().out
    assert "asst_new" in out and "+12025550100" in out
    assert "https://clinic.example.com/voice/vapi" in out


def test_provision_updates_existing_assistant_and_repoints_existing_number(tmp_path, monkeypatch, capsys):
    module = load_provision_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setenv("VAPI_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://clinic.example.com")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_old")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_old")

    fake = FakeVapiClient(
        {
            ("PATCH", "/assistant/asst_old"): {"id": "asst_old"},
            ("GET", "/phone-number/ph_old"): {"id": "ph_old", "number": "+12025550100", "assistantId": "asst_someone_else"},
            ("PATCH", "/phone-number/ph_old"): {"id": "ph_old", "number": "+12025550100", "assistantId": "asst_old"},
        }
    )
    monkeypatch.setattr(module, "VapiClient", lambda api_key: fake)

    assert module.main([]) == 0

    assert [(method, path) for method, path, _ in fake.calls] == [
        ("PATCH", "/assistant/asst_old"),
        ("GET", "/phone-number/ph_old"),
        ("PATCH", "/phone-number/ph_old"),
    ]
    assert fake.calls[2][2] == {"assistantId": "asst_old"}
    assert "Using existing phone number" in capsys.readouterr().out
    # No .env existed in tmp_path, so nothing is written there and no stray file appears.
    assert not (tmp_path / ".env").exists()
