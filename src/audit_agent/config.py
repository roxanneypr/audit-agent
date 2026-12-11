"""Application settings, loaded from environment variables and `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="AUDIT_",
        extra="ignore",
    )

    # --- LLM -----------------------------------------------------------------
    llm_provider: Literal["openai", "anthropic"] = "anthropic"
    llm_model: str | None = Field(
        default=None,
        description="Model id. Defaults to a sensible model for the chosen provider.",
    )
    llm_temperature: float | None = Field(
        default=None,
        description="Leave unset for models that only accept their default temperature.",
    )
    llm_max_tokens: int = Field(
        default=16_000,
        description="Output budget per call. Reasoning models (GPT-5) spend part of it thinking.",
    )
    llm_reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = Field(
        default="low",
        description="OpenAI reasoning models only (gpt-5*, o*). Lower = faster and cheaper.",
    )
    llm_timeout_s: float = 120.0
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")

    # --- Google APIs -----------------------------------------------------------
    google_places_api_key: SecretStr | None = Field(
        default=None, validation_alias="GOOGLE_PLACES_API_KEY"
    )
    pagespeed_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="PAGESPEED_API_KEY",
        description="Free Google Cloud key. Keyless calls share a global quota (frequent 429s).",
    )
    pagespeed_timeout_s: float = 90.0

    # --- Scraping --------------------------------------------------------------
    http_timeout_s: float = 20.0
    user_agent: str = "audit-agent/0.1 (+https://github.com/roxanneypr/audit-agent)"
    max_html_bytes: int = 3_000_000

    # --- RAG -------------------------------------------------------------------
    chroma_path: Path = PROJECT_ROOT / ".chroma"
    chroma_collection: str = "best_practices"
    knowledge_base_dir: Path = PROJECT_ROOT / "knowledge_base"
    embedding_provider: Literal["default", "openai"] = Field(
        default="default",
        description="'default' = Chroma's local ONNX MiniLM model (no API key needed).",
    )
    openai_embedding_model: str = "text-embedding-3-small"
    rag_top_k: int = 4

    # --- Orchestration ---------------------------------------------------------
    max_supervisor_steps: int = 10
    max_agent_iterations: int = 6
    max_agent_visits: int = Field(
        default=2, description="How many times the supervisor may send work to the same agent."
    )

    @field_validator(
        "openai_api_key",
        "anthropic_api_key",
        "google_places_api_key",
        "pagespeed_api_key",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        # `KEY=` in .env means "not configured", not "configured with an empty key".
        if isinstance(value, str) and not value.strip():
            return None
        return value


DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-5.4-mini",
}


@lru_cache
def get_settings() -> Settings:
    return Settings()
