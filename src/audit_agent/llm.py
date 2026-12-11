"""LLM provider factory: returns a LangChain chat model for the configured provider."""

from langchain_core.language_models import BaseChatModel

from audit_agent.config import DEFAULT_MODELS, Settings, get_settings


class LLMConfigError(RuntimeError):
    """Raised when the configured provider is missing credentials."""


def get_chat_model(settings: Settings | None = None) -> BaseChatModel:
    """Build the chat model selected by `AUDIT_LLM_PROVIDER`.

    Imports are local so that only the chosen provider's SDK is loaded.
    """
    settings = settings or get_settings()
    model = settings.llm_model or DEFAULT_MODELS[settings.llm_provider]
    common: dict = {
        "model": model,
        "max_tokens": settings.llm_max_tokens,
        "timeout": settings.llm_timeout_s,
        "max_retries": 2,
    }
    if settings.llm_temperature is not None:
        common["temperature"] = settings.llm_temperature

    if settings.llm_provider == "anthropic":
        if settings.anthropic_api_key is None:
            raise LLMConfigError("ANTHROPIC_API_KEY is not set (AUDIT_LLM_PROVIDER=anthropic).")
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(api_key=settings.anthropic_api_key, **common)

    if settings.llm_provider == "openai":
        if settings.openai_api_key is None:
            raise LLMConfigError("OPENAI_API_KEY is not set (AUDIT_LLM_PROVIDER=openai).")
        from langchain_openai import ChatOpenAI

        if is_openai_reasoning_model(model):
            # Newer reasoning models only allow function tools + reasoning effort on the
            # Responses API (Chat Completions rejects the combination).
            common["use_responses_api"] = True
            if settings.llm_reasoning_effort:
                common["reasoning_effort"] = settings.llm_reasoning_effort
        return ChatOpenAI(api_key=settings.openai_api_key, **common)

    raise LLMConfigError(f"Unknown LLM provider: {settings.llm_provider!r}")


def is_openai_reasoning_model(model: str) -> bool:
    return model.startswith(("gpt-5", "o1", "o3", "o4"))
