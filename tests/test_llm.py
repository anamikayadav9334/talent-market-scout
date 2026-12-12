"""The model factory: fallback order, one shared rate limiter, clear error without keys.

Models are only constructed here, never called, so fake keys are enough.
"""

import pytest
from langchain_core.runnables import RunnableWithFallbacks
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from scout import config, llm
from scout.schemas import QA


def use_keys(monkeypatch: pytest.MonkeyPatch, **keys: str) -> None:
    monkeypatch.setattr(config, "get_secret", keys.get)


def test_both_keys_give_gemini_then_groq_sharing_one_rate_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_keys(monkeypatch, GOOGLE_API_KEY="fake-google", GROQ_API_KEY="fake-groq")
    primary, fallback = llm.chat_models()
    assert isinstance(primary, ChatGoogleGenerativeAI)
    assert isinstance(fallback, ChatGroq)
    assert primary.rate_limiter is llm.rate_limiter
    assert fallback.rate_limiter is llm.rate_limiter
    assert primary.temperature == config.PRIMARY_TEMPERATURE
    # langchain-groq replaces a temperature of exactly 0 with 1e-8 when the model is built.
    assert fallback.temperature == pytest.approx(config.FALLBACK_TEMPERATURE, abs=1e-6)


def test_structured_and_tool_models_chain_the_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    use_keys(monkeypatch, GOOGLE_API_KEY="fake-google", GROQ_API_KEY="fake-groq")
    assert isinstance(llm.get_structured(QA), RunnableWithFallbacks)
    assert isinstance(llm.get_tool_model(), RunnableWithFallbacks)


def test_one_key_uses_that_model_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    use_keys(monkeypatch, GROQ_API_KEY="fake-groq")
    models = llm.chat_models()
    assert [type(model) for model in models] == [ChatGroq]
    assert not isinstance(llm.get_structured(QA), RunnableWithFallbacks)


def test_no_keys_give_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    use_keys(monkeypatch)
    with pytest.raises(llm.MissingModelKeyError, match="No model key"):
        llm.get_structured(QA)
