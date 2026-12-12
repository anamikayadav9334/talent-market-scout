"""The one model factory (section 22, alignment rule 1). No node creates a model itself.

Gemini is primary and Groq is the fallback. Structured output is applied to each model before
chaining fallbacks, because .with_fallbacks() on a raw model would lose it (section 0 #12).
Models are built fresh on every call: their async HTTP clients belong to the event loop that
created them, and every user action runs in a new loop. The rate limiter is shared.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

from scout import config
from scout.tools import search_jobs

# One limiter for both models and every node, including parallel batches (alignment rule 2).
rate_limiter = InMemoryRateLimiter(
    requests_per_second=config.LLM_REQUESTS_PER_MINUTE / 60,
    check_every_n_seconds=config.RATE_LIMITER_CHECK_EVERY_S,
)


class MissingModelKeyError(RuntimeError):
    """Neither GOOGLE_API_KEY nor GROQ_API_KEY is set."""


class EmptyAnswerError(ValueError):
    """The model returned no structured answer (for example, it skipped the tool call)."""


def require_answer(answer: BaseModel | None) -> BaseModel:
    """Turn an empty structured answer into an error, so retry and fallback still apply."""
    if answer is None:
        raise EmptyAnswerError("The model returned no structured answer.")
    return answer


def get_structured(schema: type[BaseModel]) -> Runnable:
    """Return a runnable that answers with `schema`.

    The primary model gets one retry for malformed or empty output, then the fallback model
    is tried. With only one key configured, that one model is used on its own.
    """
    structured = [
        model.with_structured_output(schema) | RunnableLambda(require_answer)
        for model in chat_models()
    ]
    primary = structured[0].with_retry(stop_after_attempt=config.LLM_STRUCTURED_ATTEMPTS)
    if len(structured) == 1:
        return primary
    return primary.with_fallbacks(structured[1:])


def get_tool_model() -> Runnable:
    """Return the model with search_jobs bound, falling back to the second model on errors."""
    with_tools = [model.bind_tools([search_jobs]) for model in chat_models()]
    if len(with_tools) == 1:
        return with_tools[0]
    return with_tools[0].with_fallbacks(with_tools[1:])


def chat_models() -> list[BaseChatModel]:
    """Return the configured models in fallback order: Gemini first, then Groq."""
    models: list[BaseChatModel] = []
    google_key = config.get_secret("GOOGLE_API_KEY")
    if google_key:
        models.append(
            ChatGoogleGenerativeAI(
                model=config.PRIMARY_MODEL,
                api_key=google_key,
                temperature=config.PRIMARY_TEMPERATURE,
                thinking_level=config.PRIMARY_THINKING_LEVEL,
                timeout=config.LLM_TIMEOUT_S,
                max_retries=config.LLM_MAX_RETRIES,
                rate_limiter=rate_limiter,
            )
        )
    groq_key = config.get_secret("GROQ_API_KEY")
    if groq_key:
        models.append(
            ChatGroq(
                model=config.FALLBACK_MODEL,
                api_key=groq_key,
                temperature=config.FALLBACK_TEMPERATURE,
                timeout=config.LLM_TIMEOUT_S,
                max_retries=config.LLM_MAX_RETRIES,
                rate_limiter=rate_limiter,
            )
        )
    if not models:
        raise MissingModelKeyError(
            "No model key is set. Add GOOGLE_API_KEY and/or GROQ_API_KEY to .env "
            "or to the host's secrets."
        )
    return models
