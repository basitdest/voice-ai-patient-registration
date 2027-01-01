"""Create or update the Vapi assistant and inbound phone number.

Usage (from the project root, with .env filled in):

    python scripts/provision_vapi.py --dry-run   # print the assistant payload, no API calls
    python scripts/provision_vapi.py             # create/update assistant, get a number

The script is idempotent: re-running it updates the assistant whose id is in
VAPI_ASSISTANT_ID (or creates one the first time) and reuses the number in
VAPI_PHONE_NUMBER_ID. Both ids are written back to .env when the script ends.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from app.config import Settings  # noqa: E402
from app.voice.assistant_config import build_assistant_payload  # noqa: E402

VAPI_API_URL = "https://api.vapi.ai"


class ProvisionError(Exception):
    """A problem the user can fix (bad config, Vapi rejected a request)."""


class VapiApiError(ProvisionError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class VapiClient:
    def __init__(self, api_key: str):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        try:
            response = self.session.request(method, f"{VAPI_API_URL}{path}", json=payload, timeout=30)
        except requests.RequestException as exc:
            raise ProvisionError(f"Could not reach Vapi ({method} {path}): {exc}") from None

        if response.status_code >= 400:
            message = response.text.strip() or f"HTTP {response.status_code}"
            try:
                body = response.json()
                if isinstance(body, dict):
                    message = body.get("message") or body.get("error") or message
                    if isinstance(message, (dict, list)):
                        message = json.dumps(message, ensure_ascii=False)
            except ValueError:
                pass
            raise VapiApiError(response.status_code, str(message))

        if not response.content:
            return {}
        return response.json()


def upsert_env_file(path: Path, updates: dict[str, str]) -> None:
    """Replace existing KEY=... lines (keeping comments and order) or append."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(updates)
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        key_in_line = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else None
        if key_in_line in remaining:
            output.append(f"{key_in_line}={remaining.pop(key_in_line)}")
        else:
            output.append(line)
    if output and output[-1].strip():
        output.append("")
    for key, value in remaining.items():
        output.append(f"{key}={value}")
    path.write_text("\n".join(output) + "\n", encoding="utf-8")


def ensure_assistant(client: VapiClient, settings: Settings, payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if settings.vapi_assistant_id:
        try:
            assistant = client.request("PATCH", f"/assistant/{settings.vapi_assistant_id}", payload)
            assistant_id = assistant.get("id") or settings.vapi_assistant_id
            print(f"Updated existing Vapi assistant: {assistant_id}")
            return assistant_id, assistant
        except VapiApiError as exc:
            if exc.status_code != 404:
                raise
            print("VAPI_ASSISTANT_ID was not found in this Vapi account; creating a new assistant instead.")

    assistant = client.request("POST", "/assistant", payload)
    assistant_id = assistant.get("id")
    if not assistant_id:
        raise ProvisionError(f"Vapi did not return an assistant id: {assistant}")
    print(f"Created Vapi assistant: {assistant_id}")
    return assistant_id, assistant


def _print_existing_numbers(client: VapiClient) -> None:
    try:
        numbers = client.request("GET", "/phone-number")
    except ProvisionError:
        return
    if not isinstance(numbers, list) or not numbers:
        return
    print("\nPhone numbers already in this Vapi account:")
    for number in numbers:
        number_id = number.get("id")
        digits = number.get("number") or "(provisioning)"
        print(f"  - {digits}  id={number_id}  assistantId={number.get('assistantId')}")
    print("To reuse one, put its id in VAPI_PHONE_NUMBER_ID in .env and run this script again.")


def ensure_phone_number(client: VapiClient, settings: Settings, assistant_id: str) -> tuple[str, dict[str, Any]]:
    if settings.vapi_phone_number_id:
        number_id = settings.vapi_phone_number_id
        try:
            number = client.request("GET", f"/phone-number/{number_id}")
            if number.get("assistantId") != assistant_id:
                # Keep the existing number pointed at the current assistant.
                number = client.request("PATCH", f"/phone-number/{number_id}", {"assistantId": assistant_id})
            print(f"Using existing phone number: {number.get('number') or number_id} ({number_id})")
            return number_id, number
        except ProvisionError as exc:
            raise ProvisionError(
                f"Could not use VAPI_PHONE_NUMBER_ID={number_id}: {exc}"
            ) from None

    # Vapi offers one free US inbound number per organization. The number is
    # inbound only and may take a few minutes to finish provisioning.
    request_body = {
        "provider": "vapi",
        "numberDesiredAreaCode": settings.vapi_area_code or "any",
        "assistantId": assistant_id,
        "name": f"{settings.clinic_name} intake line",
    }
    try:
        number = client.request("POST", "/phone-number", request_body)
    except VapiApiError as exc:
        print(f"\nVapi could not create a phone number: {exc}", file=sys.stderr)
        print(
            "Notes: Vapi's free numbers are limited to one per organization and are inbound only. "
            "If the requested area code is unavailable, set VAPI_AREA_CODE=any and try again.",
            file=sys.stderr,
        )
        _print_existing_numbers(client)
        raise SystemExit(1) from None

    number_id = number.get("id")
    if not number_id:
        raise ProvisionError(f"Vapi did not return a phone number id: {number}")
    print(f"Created phone number: {number.get('number') or '(provisioning, check the Vapi dashboard)'} ({number_id})")
    return number_id, number


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Print the assistant payload and exit without calling Vapi.")
    args = parser.parse_args(argv)

    env_path = ROOT / ".env"
    load_dotenv(env_path, override=False)
    settings = Settings()

    payload = build_assistant_payload(settings)

    if args.dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    if not settings.vapi_api_key:
        print("VAPI_API_KEY is not set. Add it to .env (see .env.example) and run again.", file=sys.stderr)
        return 1

    public_base = settings.public_base_url.rstrip("/")
    if not public_base.startswith("https://"):
        print(
            "PUBLIC_BASE_URL must be the public HTTPS address of this server (for example "
            "https://patient-intake.onrender.com). Vapi cannot reach localhost or plain HTTP.\n"
            "Deploy the API first or start a tunnel, put the URL in .env, then run this script again.",
            file=sys.stderr,
        )
        return 1

    client = VapiClient(settings.vapi_api_key)
    try:
        assistant_id, _assistant = ensure_assistant(client, settings, payload)
        phone_id, phone = ensure_phone_number(client, settings, assistant_id)
    except ProvisionError as exc:
        print(f"\nProvisioning failed: {exc}", file=sys.stderr)
        return 1

    env_updates = {"VAPI_ASSISTANT_ID": assistant_id, "VAPI_PHONE_NUMBER_ID": phone_id}
    if env_path.exists():
        upsert_env_file(env_path, env_updates)
        print("Saved VAPI_ASSISTANT_ID and VAPI_PHONE_NUMBER_ID to .env")
    else:
        print("Create a .env file with these two lines so later runs update the same resources:")
        for key, value in env_updates.items():
            print(f"  {key}={value}")

    print("\nDone. Summary")
    print(f"  Assistant id : {assistant_id}")
    print(f"  Phone number : {phone.get('number') or '(provisioning - refresh the Vapi dashboard in a minute)'}")
    print(f"  Webhook URL  : {public_base}/voice/vapi")
    print(f"  Dashboard    : {public_base}/dashboard")
    print("\nIf you deploy the API somewhere new, update PUBLIC_BASE_URL in .env and run this script again")
    print("so Vapi sends webhooks to the new address.")
    print("Call the number above and try: \"Hi, I'd like to register as a new patient.\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
