"""Application configuration loaded from environment variables / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- General ---
    app_name: str = "KnowSphere AI"
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:8501"])

    # --- Database ---
    database_url: str = "postgresql+psycopg://knowsphere:knowsphere@localhost:5432/knowsphere"

    # --- Security ---
    secret_key: str = "change-me-in-.env"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    invitation_expire_days: int = 7
    password_reset_expire_minutes: int = 30
    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 20
    # Public deployments: set False so only invited users (or a Super Admin) can create
    # accounts/organizations. "Create organization" is then hidden in the UI.
    allow_public_registration: bool = True
    # Optional message shown on the sign-in page (e.g. demo login details for a portfolio demo).
    public_demo_notice: str | None = None
    # Swagger/ReDoc. None = enabled except when ENVIRONMENT=production.
    enable_api_docs: bool | None = None

    # --- Storage ---
    # database = store original files in PostgreSQL (for hosts without a persistent disk)
    storage_backend: Literal["local", "s3", "database"] = "local"
    storage_dir: Path = PROJECT_ROOT / "storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    max_upload_mb: int = 25

    # --- Background processing ---
    processing_mode: Literal["celery", "inline"] = "inline"
    redis_url: str = "redis://localhost:6379/0"

    # --- Embeddings ---
    # api = OpenAI-compatible /embeddings endpoint (e.g. Gemini); no local model needed
    embedding_provider: Literal["sentence-transformers", "hash", "api"] = "sentence-transformers"
    embedding_base_url: str | None = None  # defaults to LLM_BASE_URL
    embedding_api_key: str | None = None  # defaults to LLM_API_KEY
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    embedding_batch_size: int = 32
    # Some retrieval models expect an instruction prefix on queries (e.g. BGE:
    # "Represent this sentence for searching relevant passages: ", E5: "query: ").
    embedding_query_prefix: str = ""

    # --- Chunking ---
    chunk_size: int = 500
    chunk_overlap: int = 80

    # --- Retrieval ---
    retrieval_top_k: int = 6
    retrieval_min_score: float = 0.24

    # --- LLM ---
    llm_provider: Literal["none", "openai", "ollama"] = "none"
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_temperature: float = 0.1
    # Output budget. "Thinking" models (Gemini 2.5+/3.x, o-series...) spend part of it on
    # hidden reasoning, so keep it generous.
    llm_max_tokens: int = 2048
    # Optional: "none" | "minimal" | "low" | "medium" | "high". Sent as `reasoning_effort`
    # only when set. "low" keeps thinking models fast and avoids truncated answers.
    llm_reasoning_effort: str | None = None
    llm_timeout_seconds: float = 60.0
    ollama_base_url: str = "http://localhost:11434"

    # --- Bootstrap ---
    bootstrap_superadmin_email: str | None = None
    bootstrap_superadmin_password: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("database_url", mode="after")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        """Accept plain postgres:// URLs as given by Neon, Render, Supabase..."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @field_validator("storage_dir", mode="after")
    @classmethod
    def _absolute_storage(cls, v: Path) -> Path:
        return v if v.is_absolute() else (PROJECT_ROOT / v).resolve()

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def api_docs_enabled(self) -> bool:
        if self.enable_api_docs is not None:
            return self.enable_api_docs
        return self.environment != "production"

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "openai":
            return bool(self.llm_api_key)
        return self.llm_provider == "ollama"


@lru_cache
def get_settings() -> Settings:
    return Settings()
