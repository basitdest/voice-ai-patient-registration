# Voice AI Agent — Patient Registration

A phone agent that registers new patients for a U.S. clinic through natural conversation, plus the backend it talks to: a persistent database, a REST API, the Vapi webhook, and a small read-only dashboard.

The agent is called **Clara**. A caller dials a real U.S. number, Clara collects the required demographics, offers the optional ones in one polite bundle, reads everything back, saves the record after an explicit confirmation, and ends with *"You're all set, Jane."* Returning callers are recognized by phone number and offered an update instead of a duplicate.

| | |
| --- | --- |
| **Phone number to call** | **+1 (978) 363-9109** |
| **API base URL** | **https://jail-window-ash-owns.trycloudflare.com** |
| **Dashboard** | **https://jail-window-ash-owns.trycloudflare.com/dashboard** |
| **Interactive API docs (Swagger)** | **https://jail-window-ash-owns.trycloudflare.com/docs** |
| **Repository** | **https://github.com/basitdest/voice-ai-patient-registration** |

> **Hosting note:** the live API is served from my development machine through a Cloudflare quick tunnel, so the URL above only answers while that machine and the tunnel are running. If it stops responding, the tunnel has expired: ping me and I will restart it, or run the project locally with the [quick start](#quick-start-local). Restarting takes one command (`scripts\start_public_demo.ps1 -Provision`) which also re-points the Vapi assistant at the new URL. Everything else in this README is true of the code in this repository. No authentication is needed to call the number or use the API for this review; please use fictional data only.

---

## Contents

1. [What happens during a call](#what-happens-during-a-call)
2. [Architecture](#architecture)
3. [Tech stack and why](#tech-stack-and-why)
4. [Repository layout](#repository-layout)
5. [Quick start (local)](#quick-start-local)
6. [Environment variables](#environment-variables)
7. [REST API](#rest-api)
8. [Data model and validation](#data-model-and-validation)
9. [The voice agent](#the-voice-agent)
10. [Edge cases and failure handling](#edge-cases-and-failure-handling)
11. [Bonus items](#bonus-items)
12. [Tests](#tests)
13. [Deployment](#deployment)
14. [Provisioning Vapi](#provisioning-vapi)
15. [Trying the live agent](#trying-the-live-agent)
16. [Logging and observability](#logging-and-observability)
17. [Security notes](#security-notes)
18. [Trade-offs and known limitations](#trade-offs-and-known-limitations)
19. [Next steps](#next-steps)
20. [Submission checklist](#submission-checklist)

---

## What happens during a call

1. The caller dials the Vapi number. Vapi streams audio to Deepgram for speech-to-text, runs the conversation with an OpenAI model, and speaks through a Vapi voice.
2. Clara greets the caller and collects: first and last name, phone number (caller ID is offered as the default), date of birth, sex, email, street address, apartment/suite (only if there is one), city, state, and ZIP code.
3. She offers the optional extras **once**, together: *"I can also add your insurance information, an emergency contact, and your preferred language. Would you like to provide any of those?"* If the caller declines, nothing more is asked.
4. Clara reads the full summary back and asks *"Does all of that sound correct?"* Corrections are accepted at any point, including during the read-back.
5. On a clear "yes" she calls the `save_patient` tool. The backend validates and writes the record and returns either the saved patient or field-specific errors.
6. If a field is invalid, the tool result names that field, and Clara re-asks only for it (for example a 3-digit phone number or a future date of birth). If the database write fails, she apologizes, retries once, and tells the caller the system is unavailable rather than claiming success.
7. On success she says *"You're all set, Jane. You're registered."* and calls the Hang Up tool, which says one goodbye and ends the call.
8. After the call, Vapi sends an `end-of-call-report` with the transcript, summary, and recording link. The webhook stores it and links it to the patient the call created or updated.

For returning callers, the `lookup_patient` tool runs against the caller's number (caller ID at the start, or the number they give). A match turns the flow into an update after the caller agrees.

---

## Architecture

```mermaid
flowchart LR
    Caller([Caller on a U.S. phone]) <-->|audio| Vapi[Vapi<br/>telephony + STT + LLM + TTS]
    Vapi -->|POST /voice/vapi<br/>tool-calls, end-of-call-report| API
    Operator([Reviewer / browser]) -->|REST + dashboard| API

    subgraph Service[FastAPI service]
        direction TB
        API[REST API<br/>app/api/patients.py]
        Voice[Vapi webhook<br/>app/voice/webhook.py]
        Tools[Tool handlers<br/>app/voice/tools.py]
        Services[Patient service<br/>app/services.py]
        Validators[Validation rules<br/>app/validators.py]
        Logs[Call logs<br/>app/call_logs.py]
        Dashboard[GET /dashboard<br/>static/]
    end

    API --> Services
    Voice --> Tools --> Services
    Voice --> Logs
    Services --> Validators
    Services --> DB[(Database<br/>SQLite locally / Postgres in the cloud)]
    Logs --> DB
    Dashboard --> API
```

A single webhook endpoint, `POST /voice/vapi`, receives everything Vapi sends. The tool definitions are attached inline to the assistant, so there is no separate tool server to keep in sync.

```mermaid
sequenceDiagram
    autonumber
    participant C as Caller
    participant V as Vapi (STT · LLM · TTS)
    participant A as FastAPI backend
    participant D as Database

    C->>V: "Hi, I'd like to register"
    V->>C: opening greeting, asks for name
    V->>A: tool-calls lookup_patient(caller ID)
    A->>D: SELECT active patient by phone
    A-->>V: {"ok":true,"found":false}
    C->>V: gives details over several turns
    V->>C: reads back everything, asks to confirm
    C->>V: "Yes, that's right"
    V->>A: tool-calls save_patient(mode=create, ...)
    A->>A: validate + sanitize fields
    A->>D: INSERT patient, link call id
    A-->>V: {"ok":true,"patient":{...}}
    V->>C: "You're all set, Jane." then endCall says goodbye
    V->>A: end-of-call-report (transcript, summary)
    A->>D: UPSERT call_logs by Vapi call id
```

**Separation of concerns**

| Layer | Where | Responsibility |
| --- | --- | --- |
| Telephony, STT, TTS, conversation | Vapi assistant (provisioned from `app/voice/`) | Audio, turn-taking, language, calling tools |
| Prompt and tool schemas | `app/voice/prompt.py`, `app/voice/tools.py`, `app/voice/assistant_config.py` | What the model is told and which tools it can call |
| Webhook | `app/voice/webhook.py` | Authenticate Vapi, run tool calls, store the end-of-call report |
| Business rules | `app/services.py` | List/filter, create, partial update, soft delete, lookup |
| Validation | `app/validators.py`, `app/schemas.py` | One source of truth, shared by REST and voice |
| Persistence | `app/models.py`, `app/database.py` | SQLAlchemy models, constraints, sessions |
| REST API | `app/api/patients.py`, `app/errors.py` | Endpoints, status codes, response envelope |
| Dashboard | `static/` | Read-only HTML/CSS/JS over the REST API |

The voice tool handlers and the REST API call the same service layer and the same validators. There is no second implementation of the rules for the phone path.

---

## Tech stack and why

| Choice | Why |
| --- | --- |
| **Vapi** for telephony + voice pipeline | The assessment explicitly points to it as the fastest path. It gives a real U.S. number, inbound calls, Deepgram transcription, an OpenAI model, a natural voice, and tool calling behind one webhook. That left my time for the prompt, tools, backend, and failure handling instead of audio plumbing. |
| **OpenAI `gpt-6-luna` through Vapi** (`reasoningEffort: "none"`) | Vapi's current quickstart model. Low reasoning effort keeps replies fast, which matters more than deep reasoning for a structured intake conversation. Configurable via `VAPI_MODEL`. |
| **Deepgram `nova-3` with `language: "multi"`** | Handles English and Spanish, including mid-call switching, so a caller can say "Hablo español" and continue naturally. |
| **Vapi voice `Clara` (version 2, `language: "auto"`)** | Natural, professional voice that detects the conversation's language automatically, so the Spanish path gets a Spanish voice without extra wiring. |
| **Python 3 + FastAPI** | I can build and test a typed, async-ready HTTP service quickly. FastAPI gives automatic OpenAPI docs at `/docs` for reviewers and readable dependency injection for database sessions. |
| **SQLAlchemy 2 + SQLite, Postgres in the cloud** | SQLite makes local setup zero-configuration. `DATABASE_URL` switches to Postgres on Render/Railway without code changes, which is what keeps data across restarts in a deployed environment. |
| **Pydantic v2** | Field-level validators give one place for normalization rules and produce the field-specific messages the voice agent reads back. |
| **Vanilla HTML/CSS/JS dashboard** | No build step, no framework, no extra deploy target. It is served by the same FastAPI process. |
| **pytest + FastAPI TestClient** | Fast, hermetic tests against a temporary SQLite file; Vapi payloads are replayed as realistic JSON. |

**Considered and not used:** building STT/TTS/telephony directly on Twilio + Deepgram + ElevenLabs (more moving parts than the time box allows), Retell/Bland (equivalent to Vapi but I had the most current documentation for Vapi), and Node/Express (no Node toolchain on the machine, and Python is my faster path). Appointment scheduling and a separate call-analytics service were left out on purpose to protect the core flow (see [Next steps](#next-steps)).

---

## Repository layout

```text
.
├── app/
│   ├── main.py                 # FastAPI app factory, logging, startup (init_db + optional seed)
│   ├── config.py               # Settings loaded from environment / .env
│   ├── database.py             # Engine, session factory, SQLite FK pragma, get_db dependency
│   ├── models.py               # Patient and CallLog tables with check constraints
│   ├── validators.py           # Normalization + validation rules (single source of truth)
│   ├── schemas.py              # Pydantic request models (PatientCreate, PatientUpdate)
│   ├── serialization.py        # API / voice representations and UTC timestamp helpers
│   ├── services.py             # Patient business logic: list, get, create, update, soft delete
│   ├── call_logs.py            # Link calls to patients; store transcripts/summaries idempotently
│   ├── errors.py               # ApiError, consistent envelope, exception handlers
│   ├── seed.py                 # Two fictional demo patients
│   ├── api/
│   │   └── patients.py         # REST endpoints under /patients
│   └── voice/
│       ├── prompt.py           # System prompt + opening line, with design notes
│       ├── tools.py            # Vapi tool schemas and server-side handlers
│       ├── assistant_config.py # Builds the Vapi assistant payload from settings
│       └── webhook.py          # POST /voice/vapi (tool-calls + end-of-call-report)
├── static/
│   ├── dashboard.html          # Read-only patient dashboard
│   ├── dashboard.css
│   └── dashboard.js
├── scripts/
│   ├── provision_vapi.py       # Create/update Vapi assistant + phone number (idempotent)
│   ├── start_public_demo.ps1   # Run locally behind a Cloudflare quick tunnel (Windows)
│   └── seed.py                 # Seed demo data directly
├── tests/
│   ├── conftest.py             # Test app against a temporary SQLite database
│   ├── test_patients_api.py    # REST CRUD, filters, validation, envelope, soft delete
│   ├── test_voice_webhook.py   # Vapi tool-call + end-of-call-report contract
│   ├── test_validators.py      # Field normalization/validation rules
│   └── test_assistant_config.py# Assistant payload, prompt, provisioning helpers
├── requirements.txt            # Runtime dependencies
├── requirements-dev.txt        # + pytest, httpx
├── Dockerfile / .dockerignore  # Container image for any host
├── Procfile                    # Start command for Railway / Heroku-style hosts
├── render.yaml                 # Render Blueprint: web service + Postgres
├── pytest.ini
├── .env.example                # Every setting with comments
└── README.md
```

---

## Quick start (local)

Requirements: Python 3.11+ (developed on 3.14) and `pip`. No Node, Docker, or database server is needed for local use.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # Windows: copy .env.example .env
uvicorn app.main:app --reload
```

Then open:

- Dashboard: <http://localhost:8000/dashboard>
- Swagger UI: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/health>

On first start the service creates `data/patients.db` and adds two fictional demo patients (Maria Alvarez and James O'Brien; 555 numbers, `example.com` email, named after no real person). Set `SEED_DEMO_DATA=false` to skip that. Data survives restarts because it lives in that file.

Run the tests with:

```bash
pytest
```

To exercise the webhook locally without a Vapi account, post a `tool-calls` message with `curl` (see [the tool contract](#tool-contract)) or run `pytest tests/test_voice_webhook.py -v`.

---

## Environment variables

All settings are read from environment variables, or from `.env` in the working directory. `.env` is git-ignored; `.env.example` documents every value. Nothing is hardcoded in source.

### Used by the API server

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/patients.db` | Any SQLAlchemy URL. `postgres://` and `postgresql://` are rewritten to the `psycopg` driver automatically. |
| `VOICE_WEBHOOK_SECRET` | empty | When set, `POST /voice/vapi` requires this value in the `X-Webhook-Secret` header and returns 401 otherwise. **Set this in production.** |
| `SEED_DEMO_DATA` | `true` | Insert the two demo patients if the patients table is empty. |
| `CLINIC_NAME` | `Riverside Family Health` | Clinic name (used when building the prompt and greeting; re-run provisioning after changing it). |
| `ENVIRONMENT` | `development` | Shown in the startup log line. |
| `LOG_LEVEL` | `INFO` | Root log level. |

### Used only on the machine that runs `scripts/provision_vapi.py`

| Variable | Default | Purpose |
| --- | --- | --- |
| `VAPI_API_KEY` | empty | Vapi private API key (Dashboard → API Keys). Required by the script; never needed by the server. |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Public HTTPS base URL of the deployed API. The script registers `<PUBLIC_BASE_URL>/voice/vapi` as the assistant's webhook. |
| `VAPI_ASSISTANT_ID` | empty | Filled in by the script. Re-running updates that assistant. |
| `VAPI_PHONE_NUMBER_ID` | empty | Filled in by the script. Re-running keeps that number and re-points it at the assistant. |
| `VAPI_AREA_CODE` | `any` | Desired area code for the free Vapi number, or `any`. |
| `VAPI_MODEL_PROVIDER` / `VAPI_MODEL` | `openai` / `gpt-6-luna` | LLM behind the assistant. |
| `VAPI_REASONING_EFFORT` | `none` | Set to empty to omit the field for models that do not accept it. |
| `VAPI_TEMPERATURE` | `0.4` | Model temperature. |
| `VAPI_VOICE_ID` / `VAPI_VOICE_VERSION` / `VAPI_VOICE_LANGUAGE` | `Clara` / `2` / `auto` | Vapi voice; version 2 with `auto` gives automatic language detection for Spanish. |
| `VAPI_TRANSCRIBER_LANGUAGE` | `multi` | Deepgram `nova-3` language setting (`multi` = English + Spanish; `en` for English only). |

---

## REST API

Base URL: the API base URL in the table at the top of this README (local: `http://localhost:8000`). Every response, success or failure, uses the same envelope:

```json
{ "data": { "...": "..." }, "error": null }
```

```json
{
  "data": null,
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": [{ "field": "phone_number", "message": "Phone number must be a valid 10-digit U.S. phone number." }]
  }
}
```

| Method | Path | Success | Description |
| --- | --- | --- | --- |
| `GET` | `/patients` | 200 | List active patients, newest first. Optional filters: `last_name` (exact, case-insensitive), `date_of_birth` (`MM/DD/YYYY` or `YYYY-MM-DD`), `phone_number` (formatting ignored). Filters combine with AND. |
| `GET` | `/patients/{patient_id}` | 200 | One active patient by UUID. |
| `POST` | `/patients` | 201 | Create a patient. Sets `Location: /patients/{patient_id}`. |
| `PUT` | `/patients/{patient_id}` | 200 | Partial update. Only fields present in the body change. |
| `DELETE` | `/patients/{patient_id}` | 200 | Soft delete: sets `deleted_at` (and `updated_at`) and returns the record. The row is never removed. |
| `GET` | `/patients/{patient_id}/calls` | 200 | Stored call transcripts/summaries linked to the patient (bonus). |
| `GET` | `/health` | 200 | Liveness check used by the host. |
| `GET` | `/dashboard` | 200 | Read-only patient dashboard. |
| `GET` | `/docs`, `/redoc`, `/openapi.json` | 200 | Generated API documentation. |

`GET /patients` returns `data` as an object with `patients` and `count`:

```json
{ "data": { "patients": [ { "patient_id": "…", "...": "…" } ], "count": 1 }, "error": null }
```

### Status codes

| Code | When |
| --- | --- |
| 200 | Successful read, update, delete, health check. |
| 201 | Patient created. |
| 400 | Malformed JSON body, malformed `patient_id` in the path, or an invalid filter value (`date_of_birth` not a date, `phone_number` not a U.S. number). |
| 401 | `POST /voice/vapi` without the correct `X-Webhook-Secret` (only when a secret is configured). |
| 404 | No active patient with that id (including soft-deleted records), or unknown route. |
| 422 | Request body failed validation, unknown field, or empty update. `error.details` lists each field with a human-readable message. |
| 500 | Unexpected server or database error. The message is generic; details go to the server log. |

### Examples

```bash
API=http://localhost:8000

# List active patients (filters are optional and combine with AND)
curl "$API/patients"
curl "$API/patients?last_name=Alvarez"
curl "$API/patients?date_of_birth=04/12/1988"
curl "$API/patients?phone_number=(202)%20555-0147"

# Filter with an ISO date and a plain 10-digit phone
curl "$API/patients?date_of_birth=1988-04-12&phone_number=2025550147"

# Create (201). Formatting like "(202) 555-0147", "+1 202-555-0147" is accepted.
curl -X POST "$API/patients" -H "Content-Type: application/json" -d '{
  "first_name": "Jane",
  "last_name": "Doe",
  "date_of_birth": "03/14/1985",
  "sex": "Female",
  "phone_number": "(202) 555-0147",
  "address_line_1": "123 Maple Street",
  "city": "Springfield",
  "state": "Illinois",
  "zip_code": "62704",
  "email": "jane.doe@example.com"
}'

# Read one
curl "$API/patients/<patient_id>"

# Partial update: only "city" changes
curl -X PUT "$API/patients/<patient_id>" -H "Content-Type: application/json" -d '{"city": "Chicago"}'

# Soft delete: deleted_at is set; subsequent reads return 404 and lists exclude it
curl -X DELETE "$API/patients/<patient_id>"

# Calls linked to this patient
curl "$API/patients/<patient_id>/calls"
```

A created patient looks like this (output is pretty-printed here; the API returns compact JSON):

```json
{
  "data": {
    "patient_id": "552c2d8d-451d-450c-9a95-9aeb093e1e0f",
    "first_name": "Jane",
    "last_name": "Doe",
    "date_of_birth": "1985-03-14",
    "sex": "Female",
    "phone_number": "2025550147",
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
    "emergency_contact_phone": "2025550148",
    "created_at": "2026-01-01T17:26:16.252880Z",
    "updated_at": "2026-01-01T17:26:16.252880Z",
    "deleted_at": null
  },
  "error": null
}
```

Notes on semantics:

- **Dates of birth** are accepted as `MM/DD/YYYY` (the required format) or `YYYY-MM-DD`; they are stored as `DATE` and returned as ISO `YYYY-MM-DD`.
- **Partial updates** are merged into the stored record and the *whole* record is re-validated. If any field fails, nothing is written, including the valid fields in the same request.
- **Clearing optional fields:** `PUT` with `null` (or blank text for `email`, `address_line_2`, `insurance_*`, `emergency_contact_*`) clears them. `preferred_language: null` resets it to `English`. `null` for a required field returns 422.
- **Unknown fields** are rejected with 422 rather than silently ignored, which catches typos like `zipcode`.
- **Soft delete** is one-way: there is no hard-delete or restore endpoint, and deleted rows are hidden from lists, reads, filters, and phone lookups.

---

## Data model and validation

Table `patients` (SQLAlchemy model in `app/models.py`):

| Field | Type | Null | Rules / notes |
| --- | --- | --- | --- |
| `patient_id` | UUID | no | Primary key, generated on creation. |
| `first_name` | varchar(50) | no | 1–50 chars; Unicode letters plus internal hyphens/apostrophes. |
| `last_name` | varchar(50) | no | Same as `first_name`. |
| `date_of_birth` | date | no | Real calendar date, not in the future. API input `MM/DD/YYYY` or `YYYY-MM-DD`. |
| `sex` | varchar(20) | no | `Male`, `Female`, `Other`, `Decline to Answer` (DB check constraint). |
| `phone_number` | varchar(10) | no | U.S. 10 digits, stored unformatted. `+1` prefix and punctuation are accepted. Indexed. |
| `email` | varchar(254) | yes | Validated with `email-validator`; normalized. |
| `address_line_1` | varchar(200) | no | Required street address. |
| `address_line_2` | varchar(200) | yes | Apartment, suite, or unit. |
| `city` | varchar(100) | no | 1–100 characters. |
| `state` | varchar(2) | no | 2-letter abbreviation; full state names are converted. 50 states + DC. |
| `zip_code` | varchar(10) | no | `12345` or `12345-6789`; 9 bare digits become ZIP+4. |
| `insurance_provider` | varchar(120) | yes | Free text. |
| `insurance_member_id` | varchar(64) | yes | Letters and digits only; whitespace is removed. |
| `preferred_language` | varchar(50) | no | Defaults to `English`. |
| `emergency_contact_name` | varchar(120) | yes | Free text (may include spaces). |
| `emergency_contact_phone` | varchar(10) | yes | Same normalization as `phone_number`. |
| `created_at` | timestamptz | no | UTC, set once on insert. |
| `updated_at` | timestamptz | no | UTC, refreshed on update and soft delete. |
| `deleted_at` | timestamptz | yes | UTC; `null` while active. |

Table `call_logs` (bonus, for transcripts):

| Field | Type | Notes |
| --- | --- | --- |
| `vapi_call_id` | varchar(100) | Primary key; makes report storage idempotent. |
| `patient_id` | UUID, FK → `patients.patient_id` | `null` for calls that did not save or update a patient. |
| `caller_number` | varchar(20) | Normalized caller ID when available. |
| `transcript` | text | Plain-text transcript from the end-of-call report. |
| `summary` | text | Vapi's post-call summary, when generated. |
| `recording_url` | text | Recording URL from the report (if recordings are enabled). |
| `ended_reason` | varchar(100) | Vapi's ended reason. |
| `started_at`, `ended_at`, `created_at`, `updated_at` | timestamptz | UTC. |

**Where rules are enforced**

- **Database:** NOT NULL, column lengths, primary/foreign keys, the `sex` enum check, and length checks (`phone_number = 10`, `state = 2`, ZIP length, city/name/address bounds). All are portable between SQLite and Postgres.
- **API / service layer (`app/validators.py`):** character rules for names, calendar validity and "not in the future" for dates, phone digit rules, ZIP shape, state membership, email format, alphanumeric member IDs, and text sanitization. The voice tools call the same validators.
- **Sanitization:** input text is trimmed, control characters are replaced with spaces, repeated whitespace is collapsed (except inside the free-form address fields, where single spaces are preserved). All database access goes through SQLAlchemy's parameterized queries. `sex`, `preferred_language`, and language names are mapped to fixed values.

---

## The voice agent

### How it is wired

`app/voice/assistant_config.py` builds the assistant payload, and `scripts/provision_vapi.py` creates or updates it via the Vapi API:

- **Model:** `openai` / `gpt-6-luna`, temperature `0.4`, `reasoningEffort: "none"`, with the system prompt from `app/voice/prompt.py` and three inline tools in `model.tools`.
- **Voice:** `vapi` / `Clara`, version `2`, `language: "auto"` (Vapi voices v2 auto-detect the caller's language, so the Spanish path is spoken in Spanish).
- **Transcriber:** `deepgram` / `nova-3`, `language: "multi"` (English + Spanish, including code-switching).
- **Webhook:** assistant-level `server.url = <PUBLIC_BASE_URL>/voice/vapi`, with `X-Webhook-Secret` sent in `server.headers` when `VOICE_WEBHOOK_SECRET` is set. Tool definitions have no separate server, so they all use this URL.
- **Server messages:** `tool-calls`, `end-of-call-report`, `status-update`. (Setting this list replaces Vapi's defaults, so the two messages the webhook needs are listed explicitly.)
- **Analysis:** `analysisPlan.summaryPlan.enabled = true` so the end-of-call report includes a short summary for the dashboard.
- **Hang-up:** a built-in `endCall` tool whose `request-start` message is the goodbye, in English and Spanish. The tool deliberately carries no top-level `description`: Vapi rejects the assistant payload with `each value in tools.property description should not exist` when the built-in Hang Up tool has one, so the system prompt explains when to hang up instead.

The full prompt, with the reasoning behind each section as a header comment, is in [`app/voice/prompt.py`](app/voice/prompt.py). Run `python scripts/provision_vapi.py --dry-run` to print the exact payload that is sent to Vapi.

### Prompt design

The prompt is the main conversational artifact, so it is written deliberately:

- **Persona and speech rules:** a warm, calm intake coordinator; one question at a time; one or two short sentences per turn; no markdown or lists (everything is spoken); dates read as "March 14th, 1985", phone numbers in groups, ZIP codes digit by digit.
- **The LLM owns the conversation; the backend owns the truth.** The prompt tells Clara what to collect and how to confirm, but every field is validated again by `save_patient`. She never decides on her own that data is valid.
- **Mandatory read-back and confirmation gate.** All collected fields are read back in a natural order and Clara may only call `save_patient` after a clear "yes". A correction during the read-back updates the field and requires confirmation of the corrected version.
- **Targeted repair instead of full restart.** `save_patient` returns `{ok: false, error: "validation_error", errors: [{field, message}]}`. The prompt instructs Clara to keep every correct value and re-ask only the flagged field, with example phrasing for a short phone number and an impossible or future date of birth.
- **Optional fields as one offer, not an interrogation.** After the required fields she offers insurance, emergency contact, and preferred language together, once, using wording close to the assessment's: *"I can also add your insurance information, an emergency contact, and your preferred language. Would you like to provide any of those?"* Email and apartment/suite are each asked once when relevant; declining any of them is fine.
- **Caller ID is used, not assumed.** If `{{customer.number}}` is usable, Clara looks it up immediately and asks the caller to confirm it instead of making them recite it. If it is missing or not a phone number, she simply asks.
- **Returning callers.** On `found=true` she offers the scripted line *"It looks like we already have a record for [First Name] [Last Name]. Would you like to update your information instead?"* If the caller says no (for example, someone else shares the phone), she continues as a new registration.
- **Corrections, interruptions, out-of-order answers.** The prompt explicitly tells her to accept multiple details at once and not re-ask, to stop and listen when interrupted, and to accept corrections immediately ("Thanks for catching that. I've got D-A-V-I-S.") without restarting.
- **No false success.** She may only say the record is saved when `save_patient` returns `ok=true`. On `server_error` she apologizes, retries once, and then tells the caller the system is unavailable.
- **One goodbye.** The goodbye lives on the Hang Up tool, and the prompt tells Clara not to say it herself, so the caller does not hear it twice.
- **Edge cases are named explicitly:** starting over, wanting to stop, medical emergencies (tell them to call 911), out-of-scope requests (no medical advice or billing), not asking for Social Security numbers or payment details, and not sharing other patients' information.
- **Language.** If the caller speaks Spanish or asks for it ("Hablo español"), she continues in natural Spanish, sets `preferred_language` to `Spanish` in `save_patient`, and still sends tool values in the canonical formats (English `sex` values, 2-letter state codes).

### Tool contract

All tool calls go to `POST /voice/vapi`. Vapi expects **HTTP 200 with a `results` array**, one entry per tool call, where `result` is a flat single-line string. That is why handled failures (validation errors, missing patients, database errors) are returned *inside* `result` as JSON with `ok: false` instead of as 4xx/5xx responses: a non-200 status is ignored by Vapi and the model would only be told "no result". The returned JSON is single-line, and the model turns it into speech.

**`lookup_patient(phone_number)`**

```json
{"ok":true,"found":true,"patient":{"patient_id":"…","first_name":"Maria","last_name":"Alvarez","date_of_birth":"1988-04-12","sex":"Female","phone_number":"2025550147","email":"maria.alvarez@example.com","address_line_1":"742 Evergreen Terrace","address_line_2":"Apt 2","city":"Springfield","state":"IL","zip_code":"62704","insurance_provider":"Blue Cross Blue Shield","insurance_member_id":"BCB123456789","preferred_language":"English","emergency_contact_name":"Luis Alvarez","emergency_contact_phone":"2025550148"}}
```

Not found: `{"ok":true,"found":false}`. Invalid number: `{"ok":false,"found":false,"error":"invalid_phone_number","message":"…"}`. Soft-deleted patients are ignored. Only optional fields that have values are included, keeping the payload small for the LLM.

**`save_patient(mode, patient_id?, …fields)`**

- `mode: "create"` inserts a new patient.
- `mode: "update"` with `patient_id` performs a partial update: provided fields are merged into the stored record, which is then re-validated as a whole. Fields the model leaves out keep their stored values.
- `null` values are ignored by the voice path, so a missing slot in the model's arguments can never wipe existing data. Unknown keys are ignored.

Success:

```json
{"ok":true,"mode":"create","patient":{"patient_id":"…","first_name":"Jane","…":"…"},"message":"Patient registered successfully."}
```

Validation failure (HTTP 200; names each field to re-ask):

```json
{"ok":false,"error":"validation_error","message":"Some fields need correction.","errors":[{"field":"date_of_birth","message":"Date of birth must be a valid date in MM/DD/YYYY format, for example 03/14/1985."},{"field":"phone_number","message":"Phone number must be a valid 10-digit U.S. phone number."}]}
```

Database failure (HTTP 200; the caller hears an apology, not silence):

```json
{"ok":false,"error":"server_error","message":"The record could not be saved right now. Please try again."}
```

Other handled errors: `patient_not_found` (bad or stale `patient_id` in update mode), `invalid_arguments` (arguments were not a JSON object). Any unexpected exception inside a handler is logged with a stack trace, rolled back, and returned as `server_error`.

**`endCall`** is a Vapi built-in tool; nothing is sent to this backend for it.

A raw webhook exchange looks like this:

```http
POST /voice/vapi HTTP/1.1
X-Webhook-Secret: <VOICE_WEBHOOK_SECRET>
Content-Type: application/json

{
  "message": {
    "type": "tool-calls",
    "call": { "id": "call-abc" },
    "customer": { "number": "+12025550147" },
    "toolCallList": [
      { "id": "tc-1", "type": "function",
        "function": { "name": "lookup_patient", "arguments": { "phone_number": "2025550147" } } }
    ]
  }
}
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

{"results":[{"toolCallId":"tc-1","result":"{\"ok\":true,\"found\":false}"}]}
```

`arguments` is accepted both as an object and as a JSON string, and tool-call name/arguments are read from `function.*` first with a fallback to the top level, to tolerate the payload variations Vapi has used.

### After the call

Vapi sends `end-of-call-report` to the same webhook. The handler stores `artifact.transcript`, `analysis.summary`, `artifact.recordingUrl`, `endedReason`, `startedAt`, `endedAt`, and the caller's number in `call_logs`, keyed by `message.call.id`. Saving is an upsert, so a duplicated or retried report updates the same row instead of creating a second one, and a report missing a summary does not erase a previously stored one. A failure to store the report is logged and still answered with HTTP 200 because the caller has already hung up.

`save_patient` links the current call id to the patient it created or updated before the report arrives; the report then fills in the transcript fields on the same row. If the report never arrives (or arrives for a call that saved nothing), the patient record is unaffected.

---

## Edge cases and failure handling

| Situation | What happens |
| --- | --- |
| Caller gives an invalid date of birth (impossible date, future date, two-digit year, day-first format) | `save_patient` rejects the `date_of_birth` field with a specific message; Clara re-asks for the month, day, and four-digit year only. The API rejects the same input with 422. |
| Caller gives a 3-digit phone number, letters, or a non-U.S. number | Field-specific `validation_error` for `phone_number`; Clara asks for a full 10-digit U.S. number including area code. |
| Caller gives a full state name, lowercase state, formatted phone, 9-digit ZIP, or ISO date | Accepted and normalized (`Illinois` → `IL`, `(202) 555-0147` → `2025550147`, `627041234` → `62704-1234`). |
| Caller corrects something early or during read-back | Prompt accepts the correction immediately, updates the field, and confirms the corrected summary before saving. |
| Caller wants to start over | Prompt tells Clara to acknowledge, drop the collected details, and restart from the name (caller ID may still be used). |
| Caller hangs up or the line drops mid-call | Nothing is saved before the confirmation step, so no half-complete patient record exists. The end-of-call report is still stored as an unlinked call (transcript, ended reason). The next call starts clean. |
| Database write fails while saving | `save_patient` rolls back and returns `ok: false, error: "server_error"` as HTTP 200. Clara apologizes, retries once, then says the system is unavailable and suggests calling back. She never claims the patient is registered. |
| Vapi sends duplicate or retried tool calls | Create would insert again only if the same confirmed save is replayed; updates are naturally idempotent. Report handling is an upsert keyed by call id. |
| Duplicate phone number | `lookup_patient` runs on caller ID and on any new number the caller gives; a match triggers the update offer. Two different people sharing a phone can still be registered as separate patients (phone is not unique). |
| Caller ID missing, blocked, or not a phone number | Prompt falls back to asking for the number; `lookup_patient` returns `invalid_phone_number`, and Clara asks for a valid number rather than failing the call. |
| Update references an unknown or deleted `patient_id` | `save_patient` returns `patient_not_found`; the prompt tells Clara to look the patient up again. |
| Webhook called without the shared secret | 401 with the standard error envelope; nothing is executed. |
| Webhook receives malformed JSON or no `message` | 400 with the error envelope. |
| Unknown tool name / unreadable arguments | HTTP 200 with `{"ok":false,"error":"unknown_tool"…}` or `"invalid_arguments"`, so the model can recover instead of stalling. |
| End-of-call report storage fails | Logged with stack trace; HTTP 200 is still returned. |
| Medical emergency mentioned | Prompt instructs Clara to tell the caller to hang up and call 911. |
| Out-of-scope requests (medical advice, billing, test results) | Prompt politely declines and redirects to the front desk. |

---

## Bonus items

Implemented:

- **Duplicate detection:** `lookup_patient` by phone; Clara offers the scripted update line and switches to `mode: "update"` on a yes.
- **Multi-language:** Deepgram `multi` + Vapi voice v2 `auto` + prompt instructions for Spanish ("Hablo español"), with a Spanish goodbye on the hang-up tool and `preferred_language: "Spanish"` saved.
- **Transcript/summary linked to the patient:** `call_logs` table, `GET /patients/{patient_id}/calls`, and a transcript viewer in the dashboard.
- **Dashboard:** `/dashboard`, a read-only page listing patients with filters by last name, date of birth, and phone, a detail view, and call transcripts.
- **Automated tests:** 184 tests covering the API, validation rules, the Vapi webhook contract, the assistant payload, the prompt's required behaviors, and provisioning helpers.

Not implemented:

- **Appointment scheduling.** Deliberately left out to keep the intake flow and backend tight within the time box; see [Next steps](#next-steps) for how I would add it.

---

## Tests

```bash
pytest            # 184 tests, a few seconds
pytest -v         # verbose
pytest tests/test_voice_webhook.py -v
```

The tests run against a throwaway SQLite file and never call Vapi or the network. `tests/conftest.py` sets a known webhook secret and starts a fresh database per test.

| File | What it covers |
| --- | --- |
| `tests/test_patients_api.py` | Create (201, envelope, normalization, defaults, optional fields), field-by-field 422s, unknown fields, malformed JSON (400), missing body, get/404/400, list and all filters, filter validation, partial update, clearing optional fields, null required fields, empty body, unknown fields, soft delete semantics (hidden from reads/lists/filters, row still in DB), health, dashboard/static, OpenAPI, unknown routes. |
| `tests/test_voice_webhook.py` | Shared-secret auth, malformed payloads, lookup found/not found/soft-deleted/invalid, create with object and string arguments, validation errors and recovery, updates, ignored nulls, patient-not-found, simulated database failure → `server_error` with HTTP 200, multiple tool calls in one request, unknown tool, bad arguments, end-of-call report storage, idempotency, unlinked calls, missing call id, storage failure, `/patients/{id}/calls` 404. |
| `tests/test_validators.py` | Name characters, DOB formats and leap-year/future rules, phone formats, state abbreviations and full names, ZIP/ZIP+4, sex aliases, email, member ID, preferred language, text sanitization. |
| `tests/test_assistant_config.py` | Assistant payload (server URL, secret header, server messages, model/voice/transcriber defaults, tool list and schemas, hang-up goodbyes), required prompt rules and wording, first message, `.env` upsert helper, `--dry-run`, the script's guardrails, and its create/update/attach control flow against a fake Vapi client. |

**What the tests do not cover:** a real phone call through Vapi's telephony and speech stack. That is verified manually with the checklist in [Trying the live agent](#trying-the-live-agent). The Vapi request/response shapes in the tests were built from Vapi's current documentation; if Vapi changes a field name, the webhook already tolerates the common `function.*` and top-level argument shapes.

---

## Deployment

The service is a single stateless container/process; only the database needs to persist. The live submission currently runs behind the Cloudflare quick tunnel described at the top of this README; when it moves to a permanent host, the Vapi assistant only needs its webhook URL updated (`PUBLIC_BASE_URL` then `scripts/provision_vapi.py`). Three deployment paths, in order of what I would use:

### Option A — Render (Blueprint included)

`render.yaml` defines a Python web service plus a free Postgres database and wires `DATABASE_URL` from the database into the service.

1. Push this repository to GitHub.
2. In Render: **New → Blueprint**, select the repository. When prompted, set `VOICE_WEBHOOK_SECRET` to the same long random value you put in your local `.env` (Render generates the rest).
3. After the first deploy, copy the service URL (for example `https://patient-intake-api.onrender.com`) into `PUBLIC_BASE_URL` in your local `.env` and run `python scripts/provision_vapi.py`.
4. Open `<service URL>/dashboard` to confirm the app is up (the two demo patients should be there).

Free-tier caveats, stated plainly:

- **Free web services sleep after a period of inactivity.** The first call after a nap can take 30–60 seconds to wake. Vapi's tool-call timeout is 20 seconds, so that first call could fail a tool call even though later calls work. For a review window, either keep the service warm with a free uptime pinger every 5–10 minutes, or use a paid instance / an always-on host. I would do this before submitting.
- **Free Render Postgres databases expire after their trial window.** Fine for a take-home review; not for anything long-lived.

### Option B — Railway (or any Procfile host)

1. Create a new project from the GitHub repository; Railway detects Python from `requirements.txt` / `Procfile`.
2. Add a Postgres database and set the service's `DATABASE_URL` to its connection URL (reference variable). `postgres://` is converted automatically.
3. Set `VOICE_WEBHOOK_SECRET`, `CLINIC_NAME`, `ENVIRONMENT=production`, and optionally `SEED_DEMO_DATA`.
4. Generate a public domain, put it in `PUBLIC_BASE_URL` locally, and run the provisioning script.

Railway's trial/paid instances do not sleep by default, so the cold-start issue above does not apply.

### Option C — Docker, anywhere

```bash
docker build -t patient-intake .
docker run -p 8000:8000 \
  -e VOICE_WEBHOOK_SECRET=... \
  -e DATABASE_URL=postgresql://user:pass@host:5432/patient_intake \
  -v patient-intake-data:/app/data \
  patient-intake
```

The image runs `uvicorn app.main:app` on `$PORT` (default 8000), installs only runtime requirements, and has a `HEALTHCHECK` against `/health`. Without `DATABASE_URL` it uses SQLite in `/app/data`; mount a volume there or, better, point it at Postgres so data survives container replacement.

### Tunnel for a quick demo (Windows)

If you would rather not deploy at all, `scripts/start_public_demo.ps1` starts the API and a free Cloudflare quick tunnel (no Cloudflare account needed, `cloudflared.exe` is downloaded into the git-ignored `.tools/` folder on first use):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_public_demo.ps1 -Provision
```

It prints the public `https://<random>.trycloudflare.com` URL, writes it to `PUBLIC_BASE_URL` in `.env`, and with `-Provision` re-runs the provisioning script so the Vapi assistant points at the new URL. Quick tunnels get a new random URL every time they restart, and they only work while the machine and both processes are running, so this is for trying the agent from your own computer. Stop it with `... -Stop`. Deploying (Option A/B/C above) is more reliable for a scheduled review.

---

## Provisioning Vapi

One script creates or updates everything on the Vapi side. You need a Vapi account and a private API key (Dashboard → API Keys) with access to the phone number and assistant APIs.

```bash
# 1. Fill in .env: VAPI_API_KEY, PUBLIC_BASE_URL, VOICE_WEBHOOK_SECRET
#    (VOICE_WEBHOOK_SECRET must match the value the deployed service uses.)

# 2. Optional: inspect the exact payload that will be sent
python scripts/provision_vapi.py --dry-run

# 3. Create the assistant and get the free U.S. inbound number
python scripts/provision_vapi.py
```

What the script does:

1. **Assistant.** `POST /assistant` on the first run, or `PATCH /assistant/{VAPI_ASSISTANT_ID}` on later runs (it falls back to creating a new assistant if the saved id no longer exists). The payload includes the prompt, the three tools, the voice, the transcriber, the webhook URL/secret, and the server-message list.
2. **Phone number.** If `VAPI_PHONE_NUMBER_ID` is set, it re-points that number at the current assistant. Otherwise it requests one free Vapi U.S. inbound number (`provider: "vapi"`, `numberDesiredAreaCode: VAPI_AREA_CODE` or `any`) already attached to the assistant. Vapi limits the free number to one per organization; it is inbound only and can take a few minutes to finish provisioning.
3. **Saves ids.** `VAPI_ASSISTANT_ID` and `VAPI_PHONE_NUMBER_ID` are written back into `.env` so the next run updates the same resources instead of creating duplicates.
4. **Prints a summary** with the assistant id, the phone number, the webhook URL, and the dashboard URL.

If phone-number creation fails, the script prints Vapi's message, reminds you about the one-free-number limit, and lists the numbers already in the account so you can put an existing id in `VAPI_PHONE_NUMBER_ID`.

Re-run the script whenever `PUBLIC_BASE_URL`, `CLINIC_NAME`, the prompt, the tools, or any `VAPI_*` model/voice setting changes. The API server itself does not need `VAPI_API_KEY`; it only receives webhooks.

> **If a number cannot be provisioned in time:** the repository runs fully locally with `uvicorn app.main:app`, the tests replay real Vapi payload shapes, and this section documents every step and the one-per-organization limit. The only missing piece would be the Vapi account itself.

---

## Trying the live agent

Call **+1 (978) 363-9109** and try any of these:

1. **Happy path, required fields only.** "Hi, I'd like to register as a new patient." Give a name, say the caller-ID number is fine (or give another 10-digit number), a date of birth, sex, skip email, give a street address with no apartment, city, state (try saying "Illinois" rather than "IL"), and a ZIP code. Decline the optional offer. Confirm. Expect *"You're all set, [First Name]."* followed by one goodbye. Then check the dashboard or `GET /patients`.
2. **Optional opt-in.** On the offer, say "Yes, I have insurance and an emergency contact." Provide a provider, a member ID (letters and numbers), a contact name and phone, and a preferred language. Confirm that all of it is read back and saved.
3. **Invalid data.** Say a three-digit phone number when asked, or a future date of birth. Clara should ask only for that field again.
4. **Correction.** During the read-back, say "Actually, my last name is D-A-V-I-S." She should accept it, read back the corrected part, and ask for confirmation again.
5. **Returning caller.** Call back from the same phone (or give the same number) and confirm the existing record is offered for update. Change the address, confirm, and check that the same `patient_id` was updated rather than duplicated.
6. **Spanish.** Call and say "Hablo español." The rest of the call should continue in Spanish, including the goodbye, with `preferred_language: "Spanish"` in the saved record.
7. **Start over.** Halfway through, say "Let me start over." She should restart from the name.
8. **Hang up mid-call.** Call again, give a few details, and hang up. No new patient should exist; the call may appear as an unlinked transcript in `call_logs` (not under a patient).
9. **Catch-all.** Ask "Can you give me medical advice?" (she should decline and redirect) or mention chest pain (she should tell you to call 911).

If a call fails, the server logs (and the Vapi dashboard's call logs) show the tool calls and results; the webhook logs one line per tool call and stores the report at the end.

---

## Logging and observability

Everything is logged to stdout, which Render/Railway/Docker capture. A single uvicorn process shows:

- startup line with version, environment, and database type;
- `Patient saved (create)` / `Patient saved (update)` with the **final serialized patient payload** as JSON (`app.services`);
- `Patient soft-deleted` with id and timestamp;
- `Vapi tool call: call_id=… tool=… tool_call_id=…` for each tool invocation (`app.voice.webhook`);
- `Stored call report`, the **call transcript**, and the call summary after the end-of-call report arrives (`app.call_logs`);
- HTTP access lines from uvicorn;
- stack traces for unexpected errors, with a generic 500 message returned to API clients.

Transcripts and summaries are also persisted in `call_logs`, so the dashboard's transcript view does not depend on log retention. There is no external logging stack, metrics, or tracing (see limitations).

---

## Security notes

- **No hardcoded secrets.** Everything comes from environment variables or `.env`; `.env` is git-ignored and `.env.example` contains no real values. `VAPI_API_KEY` is only read by the provisioning script.
- **Webhook authentication.** When `VOICE_WEBHOOK_SECRET` is set, `/voice/vapi` requires it in `X-Webhook-Secret` and compares in constant time. The same value is configured on the assistant's webhook headers. Without a configured secret the endpoint accepts unauthenticated posts, which is convenient only for local testing; the deployed instance has one set.
- **Input sanitization and validation.** Every write path is validated server-side; text is cleaned of control characters, bounded in length, and restricted by character class where the model requires it. Unknown JSON fields are rejected. ORM queries are parameterized.
- **Soft delete only.** `DELETE` never removes rows; there is no hard-delete code path.
- **Dashboard safety.** The dashboard is read-only and inserts caller-provided data using `textContent` (never `innerHTML`), so a malicious name cannot inject script. It calls only same-origin endpoints and no permissive CORS is enabled.
- **Minimal scope of data.** Only the fields in the assessment are collected. The prompt explicitly tells the agent not to ask for Social Security numbers, card photos, or payment details.
- **Demo data only.** This is a take-home project, not a HIPAA-covered system. Do not enter real patient data. Recording is left at Vapi's account default (not configured in the assistant payload); if Vapi produces a recording URL, it is stored and linked from the dashboard. The transcript and summary are always stored when Vapi sends them.
- **REST API is unauthenticated by design** for easy review. That is the first thing I would lock down for real use.

---

## Trade-offs and known limitations

- **Vapi-managed providers depend on the account's billing setup.** The assistant uses Vapi's default OpenAI, Deepgram, and Vapi-voice integrations. Depending on the Vapi plan, those providers are either billed through Vapi or need a connected provider key in the dashboard. If a provider is rejected when provisioning or on the first call, connect that provider in Vapi Integrations or change the `VAPI_*` settings; no code change is needed.
- **The live API currently runs behind a Cloudflare quick tunnel from my machine.** It works for calls today, but the hostname is random, changes when the tunnel restarts, and only answers while the machine stays on and awake. That was the fastest way to get a real number wired end to end; for a longer review window, a permanent host (the `render.yaml` / `Dockerfile` in this repository) is the right next step, and `scripts\start_public_demo.ps1 -Provision` shows exactly how to re-point Vapi when the URL changes.
- **Free-host cold starts.** A sleeping free instance can exceed Vapi's 20-second tool timeout on the first call. I would keep the service warm or use an always-on instance during review.
- **No authentication or rate limiting on the REST API.** Deliberate for a review-friendly demo; not acceptable for real PHI.
- **SQLite is the local default; Postgres is expected in the cloud.** On a host with an ephemeral filesystem, the SQLite file disappears on redeploy. `render.yaml` wires Postgres for that reason.
- **Schema creation uses `create_all`, not migrations.** Fine for a fresh project; adding Alembic is the first step before evolving the schema in production.
- **Webhook auth is a shared secret header, not Vapi's HMAC-signed credential.** Simpler to configure from a script and sufficient for this scope; Vapi recommends a Custom Credential with `credentialId` (and signature verification) for production, and that is a small change to the payload and endpoint.
- **The call summary uses `analysisPlan`, which Vapi marks deprecated** in favor of structured outputs. It still works and populates `analysis.summary`; if it is removed, the transcript still arrives and the dashboard simply shows no summary. Switching to a structured output is on the next-steps list.
- **The conversation is LLM-driven, so wording varies between calls.** The backend validation and tool contract are deterministic, and the prompt pins the important phrases (confirmation question, optional-fields offer, update offer, success line), but two calls will not sound identical. That is intentional.
- **The prompt is one English system prompt that instructs the model to switch to Spanish** rather than separate localized prompts. This keeps one flow to maintain; a longer Spanish conversation may occasionally mix in an English tool-format word, which the prompt addresses explicitly.
- **Names disallow internal spaces, per the brief's "alphabetic + hyphens/apostrophes" rule.** A caller whose first name is two words is re-asked; if that rule were relaxed, it is a one-line regex change.
- **The free Vapi number is inbound-only and limited to one per organization**, and it can take a few minutes to activate.
- **No appointment scheduling, no pagination on `GET /patients`, no bulk export, no audit trail beyond the call logs, no metrics or tracing.** Acceptable for 3 hours and a demo; listed below as next steps.
- **Live-call behavior was not verified by automated tests.** Tests replay the documented Vapi payload shapes; the conversational quality depends on the live model and was checked with the manual script above.

---

## Next steps

In rough priority order if this were to continue past the assessment:

1. **Authentication and authorization** on the REST API and dashboard (API keys or OAuth, per-role access), rate limiting, and request-size limits.
2. **Appointment scheduling as a follow-up tool.** After a successful save, offer the next available slots from a mock `appointments` table (`check_availability`, `book_appointment` tools), confirm the slot, and link it to the patient. The tool-contract pattern and validation layer already support adding tools.
3. **Structured outputs instead of `analysisPlan`** for the call summary and outcome, plus turning on call recording with consent where appropriate.
4. **Vapi HMAC credentials** for webhooks instead of a static header, and idempotency keys on `save_patient` tool calls so a retried create cannot duplicate a patient.
5. **Alembic migrations** and a managed Postgres with backups; indexes as the dataset grows (for example a trigram index for partial last-name search).
6. **An evaluation harness for the prompt.** Vapi's AI tester/simulations (or a small scripted caller against a staging number) covering: required-only call, optional opt-in, three-digit phone, future date of birth, correction during read-back, returning caller update vs. decline, Spanish, start-over, and a simulated save failure. Score transcripts against a checklist.
7. **Observability:** structured JSON logs with a call id on every line, error tracking (Sentry), uptime and latency alerts, and a keep-warm check for free-tier hosts.
8. **Privacy hardening** for any real use: a BAA-covered stack, encryption at rest, transcript redaction and retention limits, audit logs, and a recording-consent flow.
9. **Pagination and sorting** on `GET /patients`, and a CSV export for the front desk.

---

## Submission checklist

What is done and live for this submission:

- [x] Vapi assistant **Riverside Family Health - Patient Intake** provisioned (model, voice, transcriber, prompt, `lookup_patient`, `save_patient`, `endCall`, webhook URL and `X-Webhook-Secret` header).
- [x] U.S. inbound number **+1 (978) 363-9109** active and attached to that assistant.
- [x] API reachable over public HTTPS with `VOICE_WEBHOOK_SECRET` enabled on both sides (verified: `/health` 200, webhook 401 without the secret, 200 with it).
- [x] `.env` (Vapi key, webhook secret) excluded from git; demo seed data only (fictional patients).
- [x] 184 automated tests passing.
- [ ] A permanent host: the URL in the table at the top is a Cloudflare quick tunnel from my machine. If it expires before review, `scripts\start_public_demo.ps1 -Provision` restarts it and re-points Vapi, or deploy with the `render.yaml` / `Dockerfile` in this repository.
- [ ] Live-call walkthrough of [Trying the live agent](#trying-the-live-agent) with the reviewer's voice (the automated tests cover the webhook and prompt contract, not telephony itself).

What to send the reviewer:

- Repository URL: <https://github.com/basitdest/voice-ai-patient-registration>
- US phone number to call: **+1 (978) 363-9109**
- API base URL: **https://jail-window-ash-owns.trycloudflare.com**
- Dashboard: **https://jail-window-ash-owns.trycloudflare.com/dashboard**
- Notes: no authentication on purpose for this review; use fictional data only; the API URL is a temporary tunnel that depends on my machine staying online, so ping me if it stops answering.
