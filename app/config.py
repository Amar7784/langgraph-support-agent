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


@lru_cache
def get_settings() -> Settings:
    return Settings()
