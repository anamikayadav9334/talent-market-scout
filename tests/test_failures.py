"""Failure paths end to end: every one still reaches END with an honest brief (invariant 6).

Adzuna is mocked at the HTTP level (429 then success, bad keys); the models are FakeLLM
responders that skip tool calls, return malformed output, or are down altogether.
"""

import itertools
from collections.abc import Callable
from functools import partial
from pathlib import Path

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.graph.state import CompiledStateGraph

from scout import adzuna, config
from scout.graph import build_graph, make_persistence
from scout.schemas import BatchExtraction, PostingExtraction
from scout.state import initial_state
from tests.factories import fake_fetch, final_state, make_adzuna_fast, new_thread, raw_result, run
from tests.fakes import FakeLLM, fake_analyse

Handler = Callable[[httpx.Request], httpx.Response]
RESULTS_PER_SEARCH = 40


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    return FakeLLM().install(monkeypatch)


@pytest.fixture
def graph() -> CompiledStateGraph:
    return build_graph(*make_persistence())


@pytest.fixture
def mock_adzuna(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Handler], None]:
    """Make the real Adzuna client talk to a handler instead of the network."""
    make_adzuna_fast(monkeypatch)
    real_client = adzuna.AdzunaClient

    def install(handler: Handler) -> None:
        client = partial(
            real_client, transport=httpx.MockTransport(handler), cache_dir=tmp_path / "cache"
        )
        monkeypatch.setattr(adzuna, "AdzunaClient", client)

    return install


async def run_to_end(graph: CompiledStateGraph, request: str, **configurable: object) -> tuple:
    """Run one request to END; return the nodes that ran and the final state."""
    thread = new_thread(**configurable)
    nodes, interrupts = await run(graph, initial_state(request, "demo"), thread)
    assert interrupts == ()
    return nodes, await final_state(graph, thread)


# --- Adzuna ---------------------------------------------------------------------------------


async def test_adzuna_rate_limit_then_success_gives_a_full_brief(
    graph: CompiledStateGraph, mock_adzuna: Callable[[Handler], None]
) -> None:
    statuses: list[int] = []
    numbers = itertools.count()

    def rate_limited_once(request: httpx.Request) -> httpx.Response:
        if not statuses:
            statuses.append(429)
            return httpx.Response(429, headers={"Retry-After": "0"})
        statuses.append(200)
        results = [raw_result(next(numbers)) for _ in range(RESULTS_PER_SEARCH)]
        return httpx.Response(200, json={"count": RESULTS_PER_SEARCH, "results": results})

    mock_adzuna(rate_limited_once)
    nodes, state = await run_to_end(graph, "Data Analyst, Bangalore", offline=False)

    assert statuses[0] == 429 and 200 in statuses
    assert "broaden" not in nodes
    assert state["errors"] == []
    assert state["brief"].run_notes.relevant == 2 * RESULTS_PER_SEARCH


async def test_bad_adzuna_keys_end_with_a_clear_error_not_a_crash(
    graph: CompiledStateGraph, mock_adzuna: Callable[[Handler], None]
) -> None:
    requests: list[str] = []

    def unauthorised(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(401)

    mock_adzuna(unauthorised)
    _nodes, state = await run_to_end(graph, "Data Analyst, Bangalore", offline=False)

    brief = state["brief"]
    assert len(requests) == 3 * 2, "never retried: one request per search, two searches a round"
    assert brief.summary.startswith("No relevant Data Analyst postings were found")
    assert any(
        "Adzuna rejected the API keys (HTTP 401)" in error for error in brief.run_notes.errors
    )


# --- Models ---------------------------------------------------------------------------------


async def test_model_that_makes_no_tool_calls_falls_back_to_direct_fetch(
    graph: CompiledStateGraph, fake_llm: FakeLLM
) -> None:
    fake_llm.tool_responder = lambda _messages: AIMessage(content="I would rather not search.")
    nodes, state = await run_to_end(graph, "Data Analyst, Bangalore")

    assert "direct_fetch" in nodes and "tools" not in nodes
    assert state["brief"].run_notes.relevant > 0


async def test_malformed_output_for_one_batch_skips_only_that_batch(
    graph: CompiledStateGraph, fake_llm: FakeLLM
) -> None:
    calls = itertools.count()

    def malformed_first(messages: list[BaseMessage]) -> BatchExtraction | Exception:
        if next(calls) == 0:
            return OutputParserException("Invalid json output: {'extractions': [")
        return fake_analyse(messages)

    fake_llm.responders[BatchExtraction] = malformed_first
    _nodes, state = await run_to_end(graph, "Data Analyst, Bangalore")

    brief = state["brief"]
    assert len(state["failed_batches"]) == 1
    assert 0 < brief.run_notes.analysed < brief.run_notes.candidates
    assert all(insight.confidence != "High" for insight in brief.insights), "coverage cap"
    assert any("analyse_batch" in error for error in brief.run_notes.errors)


async def test_both_models_down_still_ship_a_brief(
    graph: CompiledStateGraph, fake_llm: FakeLLM
) -> None:
    fake_llm.fail_everything()
    nodes, state = await run_to_end(graph, "Data Analyst, India")

    brief = state["brief"]
    assert "direct_fetch" in nodes
    assert "none could be analysed" in brief.summary
    assert brief.outlook.reason == "No postings could be analysed, so no evidence either way."
    failing = {error.split(":")[0] for error in brief.run_notes.errors}
    assert {"intake", "plan", "fetch_agent"} <= failing
    assert any(name.startswith("analyse_batch") for name in failing)


# --- Thin or empty evidence -----------------------------------------------------------------


async def test_zero_postings_explain_why_and_suggest_broader_titles(
    graph: CompiledStateGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adzuna, "fetch_postings", fake_fetch(0))
    nodes, state = await run_to_end(graph, "Data Analyst, Bangalore")

    brief = state["brief"]
    assert nodes.count("broaden") == config.MAX_BROADEN_RETRIES
    assert "Try Analyst" in brief.summary
    assert brief.outlook.reason == "No postings, so no evidence either way."
    assert brief.run_notes.retries_used == config.MAX_BROADEN_RETRIES


async def test_every_candidate_rejected_as_irrelevant(
    graph: CompiledStateGraph, fake_llm: FakeLLM
) -> None:
    def nothing_relevant(messages: list[BaseMessage]) -> BatchExtraction:
        rows = fake_analyse(messages).extractions
        rejected = [PostingExtraction(**{**row.model_dump(), "relevant": False}) for row in rows]
        return BatchExtraction(extractions=rejected)

    fake_llm.responders[BatchExtraction] = nothing_relevant
    _nodes, state = await run_to_end(graph, "Data Analyst, Bangalore")

    brief = state["brief"]
    assert brief.run_notes.analysed == brief.run_notes.candidates > 0
    assert brief.run_notes.relevant == 0
    assert brief.summary.startswith("No relevant Data Analyst postings were found")
    assert brief.outlook.reason == "No relevant postings, so no evidence either way."
