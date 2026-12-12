"""Fetching: the search_jobs tool's Command, the model's tool calls, and the direct fallback."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command

from scout import adzuna, config
from scout.adzuna import AdzunaError, SearchParams, SearchResult, offline_search
from scout.nodes.direct_fetch import direct_fetch, planned_searches
from scout.nodes.fetch_agent import fetch_agent, guard_tool_calls
from scout.schemas import SearchCount, SearchPlan
from scout.state import AgentState, initial_state
from scout.tools import search_jobs
from tests.factories import fake_fetch, make_posting, make_request
from tests.fakes import FakeLLM

PLAN = SearchPlan(title_variants=["Data Analyst", "BI Analyst"], where="Bangalore")
SAVED_BANGALORE = json.loads((config.FIXTURE_DIR / "data-analyst-bangalore.json").read_text())
SEARCH_ARGS = {
    "title": "Data Analyst",
    "where": "Bangalore",
    "country": "in",
    "max_days_old": 30,
    "max_results": 50,
    "title_only": True,
}


def tool_call(**args: object) -> dict:
    return {"type": "tool_call", "id": "call-1", "name": "search_jobs", "args": args}


def planned_state(**fields: object) -> AgentState:
    state = initial_state("Data Analyst, Bangalore", "demo")
    state.update(request=make_request(), plan=PLAN, **fields)  # type: ignore[typeddict-item]
    return state


async def test_tool_command_puts_postings_and_counts_in_state() -> None:
    result = await search_jobs.ainvoke(
        tool_call(**SEARCH_ARGS), config={"configurable": {"offline": True}}
    )
    assert isinstance(result, Command)
    postings = result.update["raw_postings"]
    assert postings
    assert all(posting.source_query == "Data Analyst" for posting in postings)
    total = SAVED_BANGALORE["pages"][0]["count"]
    assert result.update["search_counts"] == [
        SearchCount(title="Data Analyst", max_days_old=30, fetched=len(postings), total=total)
    ]
    (message,) = result.update["messages"]
    assert isinstance(message, ToolMessage)
    assert message.content.startswith(
        f"{len(postings)} of {total} postings for 'Data Analyst' (titles only)"
    )
    assert "\n" not in message.content, "the model only sees a one-line summary"


async def test_failed_search_becomes_an_error_message_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(params: SearchParams, offline: bool = False) -> SearchResult:
        raise AdzunaError("Adzuna rejected the API keys (HTTP 401).")

    monkeypatch.setattr(adzuna, "fetch_postings", refuse)
    result = await search_jobs.ainvoke(tool_call(**SEARCH_ARGS), config={})
    assert "raw_postings" not in result.update
    assert "search_counts" not in result.update
    assert result.update["messages"][0].status == "error"
    assert "HTTP 401" in result.update["errors"][0]


async def test_exclude_words_never_reach_adzuna(monkeypatch: pytest.MonkeyPatch) -> None:
    """Adzuna's what_exclude drops an ad that has the word anywhere in its text: 'sales
    support' cut Texas software engineers from 1,283 to 203. clean excludes on titles instead.
    """
    queries: list[dict] = []
    found = fake_fetch(1)

    async def record(params: SearchParams, offline: bool = False) -> SearchResult:
        queries.append(params.query())
        return await found(params)

    monkeypatch.setattr(adzuna, "fetch_postings", record)
    old_habit = tool_call(**SEARCH_ARGS, exclude="sales support")
    result = await search_jobs.ainvoke(old_habit, config={})
    assert "errors" not in result.update
    state = planned_state()
    state["plan"] = PLAN.model_copy(update={"exclude_terms": ["sales"]})
    await direct_fetch(state, {"configurable": {}})

    assert len(queries) == 3
    assert not any("what_exclude" in query for query in queries)


def test_guard_pins_country_caps_results_and_drops_unknown_tools() -> None:
    model_reply = AIMessage(
        content="",
        tool_calls=[
            {"name": "search_jobs", "id": "a", "args": {**SEARCH_ARGS, "country": "us",
                                                         "max_results": 5000}},
            {"name": "delete_everything", "id": "b", "args": {}},
        ],
    )  # fmt: skip
    guarded = guard_tool_calls(model_reply, make_request(), PLAN)
    assert [call["id"] for call in guarded.tool_calls] == ["a"]
    assert guarded.tool_calls[0]["args"]["country"] == "in"
    assert guarded.tool_calls[0]["args"]["max_results"] == PLAN.target_count


async def test_fetch_agent_passes_the_models_calls_on(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeLLM().install(monkeypatch)
    update = await fetch_agent(planned_state())
    (message,) = update["messages"]
    assert [call["args"]["title"] for call in message.tool_calls] == PLAN.title_variants
    assert update["run_notes"][0].endswith("-> tools")


async def test_no_tool_calls_routes_to_direct_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLLM().install(monkeypatch)
    fake.tool_responder = lambda _messages: AIMessage(content="I would rather not search.")
    update = await fetch_agent(planned_state())
    assert update["messages"][0].tool_calls == []
    assert update["run_notes"][0].endswith("-> direct_fetch")


async def test_model_failure_also_routes_to_direct_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLLM().install(monkeypatch)
    fake.fail_everything()
    update = await fetch_agent(planned_state())
    assert update["run_notes"][0].endswith("-> direct_fetch")
    assert "models were unavailable" in update["errors"][0]


async def test_earlier_rounds_are_summarised_on_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLLM().install(monkeypatch)
    seen: list[str] = []
    fake.tool_responder = lambda messages: seen.append(messages[-1].content) or AIMessage("")
    found = [make_posting(number) for number in range(3)]
    await fetch_agent(planned_state(retry_count=1, raw_postings=found, candidates=found))
    assert "'Data Analyst': 3" in seen[0]
    assert f"at least {config.MIN_CANDIDATES}" in seen[0]


async def test_direct_fetch_keeps_successful_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    working = fake_fetch(4)

    async def half_broken(params: SearchParams, offline: bool = False) -> SearchResult:
        if params.title == "BI Analyst":
            raise AdzunaError("Adzuna could not run this search (HTTP 400).")
        return await working(params)

    monkeypatch.setattr(adzuna, "fetch_postings", half_broken)
    update = await direct_fetch(planned_state(), {"configurable": {}})
    assert len(update["raw_postings"]) == 4
    assert [counts.title for counts in update["search_counts"]] == ["Data Analyst"]
    assert "BI Analyst" in update["errors"][0]


def test_planned_searches_share_the_target() -> None:
    searches = planned_searches(PLAN, make_request())
    assert [search.max_results for search in searches] == [PLAN.target_count // 2] * 2
    assert all(search.country == "in" for search in searches)


def test_offline_replays_fixtures_for_the_same_country_only() -> None:
    params = SearchParams(title="Data Analyst", where="", country="in", max_days_old=30,
                          max_results=1000)  # fmt: skip
    assert len(offline_search(params).postings) > 0
    elsewhere = offline_search(SearchParams(**{**params.__dict__, "country": "nz"}))
    assert (elsewhere.postings, elsewhere.counts.total) == ([], 0)


def test_offline_replays_the_whole_saved_search_for_every_title() -> None:
    """Each title search gets the full saved answer; clean removes the repeats.

    Cutting each replay to its share of the target would give every search the same newest
    few postings, so an offline run would see only a slice of the saved sample.
    """
    params = SearchParams(title="BI Analyst", where="Bangalore", country="in", max_days_old=30,
                          max_results=67)  # fmt: skip
    result = offline_search(params)
    assert len(result.postings) == sum(len(page["results"]) for page in SAVED_BANGALORE["pages"])
    assert result.counts.total == SAVED_BANGALORE["pages"][0]["count"], "Adzuna's saved total"
