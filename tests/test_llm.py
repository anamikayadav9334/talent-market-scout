"""The model factory: fallback order, one shared rate limiter, clear error without keys.

Models are only constructed here, never called, so fake keys are enough.
"""

import pytest
from langchain_core.runnables import RunnableLambda, RunnableWithFallbacks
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


class StubModel:
    """A model whose structured output is always `answer` (None = it made no tool call)."""

    def __init__(self, answer: QA | None) -> None:
        self.answer = answer
        self.calls = 0

    def with_structured_output(self, schema: type) -> RunnableLambda:
        def respond(_messages: object) -> QA | None:
            self.calls += 1
            return self.answer

        return RunnableLambda(respond)


async def test_an_empty_structured_answer_is_retried_then_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = QA(question="Which city?", answer="Austin")
    primary, fallback = StubModel(None), StubModel(answer)
    monkeypatch.setattr(llm, "chat_models", lambda: [primary, fallback])

    assert await llm.get_structured(QA).ainvoke("hi") == answer
    assert primary.calls == config.LLM_STRUCTURED_ATTEMPTS


async def test_an_empty_structured_answer_from_the_only_model_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm, "chat_models", lambda: [StubModel(None)])
    with pytest.raises(llm.EmptyAnswerError):
        await llm.get_structured(QA).ainvoke("hi")
