"""Application settings loaded strictly from environment variables."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    log_level: str = "INFO"
    max_input_chars: int = 2000
    rate_limit_per_minute: int = 30
    daily_ticket_limit: int = 10
    retention_days: int = 30

    # Database (App role only in backend; MCP RO role lives ONLY in mcp_server!)
    app_db_url: str = "postgresql://helpdesk_app:change_me_app_pw@postgres:5432/employee_support_db"
    checkpoint_db_url: str = (
        "postgresql://helpdesk_app:change_me_app_pw@postgres:5432/employee_support_db"
    )

    # Auth & MCP identity
    jwt_secret: str = "dev-jwt-secret-change-in-production-min-32-chars"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    mcp_identity_secret: str = "dev-mcp-secret-change-in-production-min-32-chars-diff"
    mcp_server_url: str = "http://mcp-server:8100/mcp"
    mcp_token_ttl_seconds: int = 60

    # LLM
    llm_provider: Literal["ollama", "openai", "gemini"] = "ollama"
    llm_model: str = "llama3.2:1b"
    ollama_base_url: str = "http://host.docker.internal:11434"
    openai_api_key: str = ""
    openai_base_url: str = ""
    gemini_api_key: str = ""
    google_api_key: str = ""
    llm_temperature: float = 0.1
    llm_max_tokens: int = 320
    llm_timeout_seconds: int = 60

    @property
    def resolved_gemini_api_key(self) -> str:
        return (self.gemini_api_key or self.google_api_key).strip()

    # Embeddings
    embedding_provider: Literal["ollama", "openai"] = "ollama"
    embedding_model: str = "nomic-embed-text:latest"
    embedding_dim: int = 768

    # Vector Store
    vector_store_provider: Literal["qdrant", "chroma"] = "qdrant"
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "helpdesk_policies"
    chroma_persist_dir: str = "/data/chroma"

    # RAG
    rag_top_k: int = 2
    rag_score_threshold: float = 0.62
    documents_dir: str = "/app/documents"
    max_upload_bytes: int = 15 * 1024 * 1024
    max_upload_pages: int = 200

    # Voice
    speech_provider: Literal["local", "openai"] = "local"
    local_whisper_model: str = "tiny"
    local_tts_voice: str = "en-US-AriaNeural"
    stt_model: str = "whisper-1"
    tts_model: str = "tts-1"
    tts_voice: str = "alloy"
    max_audio_bytes: int = 10 * 1024 * 1024
    max_audio_seconds: int = 60

    # monday.com
    monday_api_token: str = ""
    monday_board_id: str = ""
    monday_api_version: str = "2025-01"
    monday_api_url: str = "https://api.monday.com/v2"
    monday_account_slug: str = ""
    monday_column_map: str = ""

    # LangSmith (Observability, Evaluation & Agent Engine)
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = "hr-it-helpdesk-agent"
    langsmith_endpoint: str = "https://api.smith.langchain.com"

    # Server
    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"
    seed_default_password: str = Field(default="Password123!")

    @property
    def langsmith_enabled(self) -> bool:
        return bool(self.langsmith_tracing and self.langsmith_api_key.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def monday_configured(self) -> bool:
        return bool(self.monday_api_token.strip() and self.monday_board_id.strip())

    @property
    def monday_columns(self) -> dict[str, str]:
        defaults = {
            "employee_id": "employee_id",
            "email": "email",
            "department": "department",
            "category": "category",
            "description": "description",
            "priority": "priority",
            "status": "status",
            "source": "source",
            "idempotency_key": "idempotency_key",
        }
        if not self.monday_column_map.strip():
            return defaults
        try:
            parsed = json.loads(self.monday_column_map)
            if isinstance(parsed, dict):
                defaults.update({str(k): str(v) for k, v in parsed.items()})
        except json.JSONDecodeError:
            pass
        return defaults


@lru_cache
def get_settings() -> Settings:
    return Settings()
