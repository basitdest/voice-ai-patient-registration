"""Builds the Vapi assistant definition from settings.

Kept separate from the provisioning script so the payload can be inspected
(`scripts/provision_vapi.py --dry-run`) and tested without calling Vapi.
"""

from __future__ import annotations

from typing import Any

from ..config import Settings
from .prompt import build_first_message, build_system_prompt
from .tools import build_tools


def build_assistant_payload(settings: Settings) -> dict[str, Any]:
    base_url = settings.public_base_url.rstrip("/")

    model: dict[str, Any] = {
        "provider": settings.vapi_model_provider,
        "model": settings.vapi_model,
        "temperature": settings.vapi_temperature,
        "messages": [
            {"role": "system", "content": build_system_prompt(settings.clinic_name)},
        ],
        "tools": build_tools(settings.clinic_name),
    }
    # "none" keeps replies fast for a form-filling conversation. Leave
    # VAPI_REASONING_EFFORT empty for models that do not accept the field.
    if settings.vapi_reasoning_effort:
        model["reasoningEffort"] = settings.vapi_reasoning_effort

    server: dict[str, Any] = {
        "url": f"{base_url}/voice/vapi",
        "timeoutSeconds": 20,
    }
    if settings.voice_webhook_secret:
        server["headers"] = {"X-Webhook-Secret": settings.voice_webhook_secret}

    return {
        "name": f"{settings.clinic_name} - Patient Intake",
        "firstMessage": build_first_message(settings.clinic_name),
        "firstMessageMode": "assistant-speaks-first",
        "model": model,
        "voice": {
            "provider": "vapi",
            "voiceId": settings.vapi_voice_id,
            "version": settings.vapi_voice_version,
            "language": settings.vapi_voice_language,
        },
        "transcriber": {
            "provider": "deepgram",
            "model": "nova-3",
            "language": settings.vapi_transcriber_language,
        },
        "server": server,
        # Setting this list replaces Vapi's defaults, so list everything the
        # webhook handles: live tool calls, call status, and the final report.
        "serverMessages": ["tool-calls", "end-of-call-report", "status-update"],
        "silenceTimeoutSeconds": 30,
        "maxDurationSeconds": 900,
        # Produces analysis.summary in the end-of-call report (shown in the
        # dashboard next to each patient's transcript).
        "analysisPlan": {"summaryPlan": {"enabled": True}},
    }
