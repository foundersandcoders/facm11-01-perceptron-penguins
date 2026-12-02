# Creates the Claude model bound to a tool list, so each workflow gets a model with only its own tools.
from langchain_anthropic import ChatAnthropic

from app.core.config import settings


def make_model(tools: list, model_name: str | None = None, max_tokens: int = 16384):
    """Create a Claude chat model that knows which tools it can call."""
    return ChatAnthropic(
        model=model_name or settings.default_model,
        api_key=settings.anthropic_api_key or None,  # None = fall back to the ANTHROPIC_API_KEY env var
        max_tokens=max_tokens,
    ).bind_tools(tools)


def make_structured_model(schema: type, model_name: str | None = None, max_tokens: int = 16384):
    """Create a Claude model with no tools that must reply with an instance of schema (a Pydantic model).

    json_schema = Anthropic's native structured outputs: forced tool calling isn't supported on newer models
    (e.g. claude-sonnet-5-5). include_raw keeps the raw reply (for token counts) and any parsing error instead of raising.
    """
    return ChatAnthropic(
        model=model_name or settings.default_model,
        api_key=settings.anthropic_api_key or None,
        max_tokens=max_tokens,
    ).with_structured_output(schema, method="json_schema", include_raw=True)
