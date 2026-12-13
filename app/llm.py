"""Pick the chat model from settings. Provider packages are imported lazily, so only the one
you configure needs to be installed and none is needed for the offline mock."""

from langchain_core.language_models.chat_models import BaseChatModel

from .config import Settings


class ConfigError(RuntimeError):
    pass


def get_chat_model(settings: Settings) -> BaseChatModel:
    p = settings.llm_provider
    if p == "mock":
        from .mock_llm import MockChatModel

        return MockChatModel()
    if p == "openai":
        if not settings.openai_api_key and not settings.openai_base_url:
            raise ConfigError("LLM_PROVIDER=openai needs OPENAI_API_KEY (or OPENAI_BASE_URL for a local server).")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key or "not-needed",
            base_url=settings.openai_base_url,
            temperature=settings.temperature,
        )
    if p == "anthropic":
        if not settings.anthropic_api_key:
            raise ConfigError("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY.")
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=settings.anthropic_model,
            api_key=settings.anthropic_api_key,
            temperature=settings.temperature,
        )
    if p == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=settings.ollama_model, base_url=settings.ollama_base_url, temperature=settings.temperature)
    raise ConfigError(f"Unknown LLM_PROVIDER {p!r}")
