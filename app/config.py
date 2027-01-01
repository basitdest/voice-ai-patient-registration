"""Application settings, loaded from environment variables or a local .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Service ---
    app_name: str = "Patient Registration Voice Agent"
    environment: str = "development"
    log_level: str = "INFO"
    public_base_url: str = "http://localhost:8000"
    clinic_name: str = "Riverside Family Health"

    # --- Database ---
    # SQLite by default so the project runs with zero setup. In the cloud, point
    # this at Postgres (Render/Railway/Neon/Supabase) to survive restarts.
    database_url: str = "sqlite:///./data/patients.db"
    seed_demo_data: bool = True

    # --- Voice webhook security ---
    # When set, Vapi must send this value in the X-Webhook-Secret header.
    voice_webhook_secret: str = ""

    # --- Vapi provisioning (only used by scripts/provision_vapi.py) ---
    vapi_api_key: str = ""
    vapi_assistant_id: str = ""
    vapi_phone_number_id: str = ""
    vapi_area_code: str = "any"
    vapi_model_provider: str = "openai"
    vapi_model: str = "gpt-6-luna"
    # "none" keeps voice responses fast. Set to an empty string when using a
    # model that does not accept reasoningEffort.
    vapi_reasoning_effort: str = "none"
    vapi_voice_id: str = "Clara"
    vapi_voice_version: int = 2
    # Vapi voices v2 detect the caller's language automatically when "auto".
    vapi_voice_language: str = "auto"
    # "multi" transcribes English and Spanish; use "en" for English only.
    vapi_transcriber_language: str = "multi"
    vapi_temperature: float = 0.4


@lru_cache
def get_settings() -> Settings:
    return Settings()
