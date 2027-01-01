"""Settings, read from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # mock      : deterministic offline "LLM", no key, no network (default; used by the tests)
    # openai    : OpenAI, or any OpenAI-compatible API via OPENAI_BASE_URL
    # anthropic : Claude via the Anthropic API
    # ollama    : a local model served by Ollama
    llm_provider: Literal["mock", "openai", "anthropic", "ollama"] = "mock"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str | None = None

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    temperature: float = 0.0
    # Hard cap on agent <-> tool round trips per ticket, so a confused model can't loop forever.
    max_tool_rounds: int = 6

    data_dir: Path = ROOT / "data"

    # SQLite file that keeps each ticket's graph state, so tickets waiting for review survive restarts.
    # Empty: in memory only. Demo-mode visitor sessions always stay in memory.
    checkpoint_db: str = ""

    # Optional shared token for the API (Authorization: Bearer ...).
    api_token: str = ""
    # Refuse to start without a real token (or demo mode). The Docker image turns this on.
    require_auth: bool = False

    # Public demo mode: each visitor gets a private help desk (tickets, refunds, escalations) tied to their
    # browser tab and deleted after DEMO_SESSION_MINUTES; nobody else sees their tickets; requests are rate limited.
    demo_mode: bool = False
    demo_session_minutes: int = 60
    demo_max_sessions: int = 50
    demo_max_tickets: int = 15
    demo_tickets_per_minute: int = 10

    # The header your proxy puts the visitor's address in, for the demo's per-visitor limits. Empty: use the
    # connection's own address, or Cloudflare's CF-Connecting-IP on Render (which sets RENDER=true).
    client_ip_header: str = ""
    render: bool = False

    # Optional links shown in the sidebar (handy on a hosted demo).
    project_url: str | None = None
    author_name: str | None = None
    author_url: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
