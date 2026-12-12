"""Every branch of every router in routing.py."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Send

from scout import config
from scout.routing import (
    route_after_approval,
    route_after_clean,
    route_after_fetch_agent,
    route_after_intake,
    route_after_plan,
)
from scout.state import AgentState, initial_state
from tests.factories import make_posting, make_request


def state_with(**fields: Any) -> AgentState:
    state = initial_state("Data Analyst, Bangalore", "demo")
    state.update(fields)  # type: ignore[typeddict-item]
    return state


# --- route_after_intake ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("is_clear", "country_supported", "clarify_rounds", "expected"),
    [
        (True, True, 0, "plan"),
        (False, True, 0, "clarify"),
        (False, True, 1, "clarify"),
        (True, False, 0, "clarify"),
        (False, True, 2, "plan"),
        (False, False, 2, "render"),
        (True, False, 2, "render"),
    ],
)
def test_route_after_intake(
    is_clear: bool, country_supported: bool, clarify_rounds: int, expected: str
) -> None:
    request = make_request(is_clear=is_clear, country_supported=country_supported)
    state = state_with(request=request, clarify_rounds=clarify_rounds)
    assert route_after_intake(state) == expected


# --- route_after_plan ------------------------------------------------------------------------


def test_route_after_plan_pauses_when_approval_is_on() -> None:
    run_config = {"configurable": {"require_plan_approval": True}}
    assert route_after_plan(state_with(), run_config) == "approve_plan"


def test_route_after_plan_continues_when_approval_is_off() -> None:
    run_config = {"configurable": {"require_plan_approval": False}}
    assert route_after_plan(state_with(), run_config) == "fetch_agent"


def test_route_after_plan_uses_config_default_when_unset() -> None:
    expected = "approve_plan" if config.REQUIRE_PLAN_APPROVAL else "fetch_agent"
    assert route_after_plan(state_with(), {"configurable": {}}) == expected


# --- route_after_approval --------------------------------------------------------------------


def test_route_after_approval_valid_plan() -> None:
    assert route_after_approval(state_with(plan_error=None)) == "fetch_agent"


def test_route_after_approval_invalid_edit_loops_back() -> None:
    state = state_with(plan_error="title_variants: at least 2 items")
    assert route_after_approval(state) == "approve_plan"


# --- route_after_fetch_agent -----------------------------------------------------------------

TOOL_CALL = {"name": "search_jobs", "args": {"title": "Data Analyst"}, "id": "call-1"}


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ([HumanMessage("find jobs"), AIMessage("", tool_calls=[TOOL_CALL])], "tools"),
        ([HumanMessage("find jobs"), AIMessage("I could not search.")], "direct_fetch"),
        ([ToolMessage("12 postings", tool_call_id="call-1")], "direct_fetch"),
        ([], "direct_fetch"),
    ],
)
def test_route_after_fetch_agent(messages: list, expected: str) -> None:
    assert route_after_fetch_agent(state_with(messages=messages)) == expected


# --- route_after_clean -----------------------------------------------------------------------


def clean_state(**fields: Any) -> AgentState:
    """A state after clean: intake has run, so the request is set."""
    return state_with(request=make_request(), **fields)


def candidates(count: int) -> list:
    return [make_posting(number, days_old=number % 30) for number in range(count)]


def test_route_after_clean_broadens_thin_evidence() -> None:
    few = candidates(config.MIN_CANDIDATES - 1)
    assert route_after_clean(clean_state(candidates=few, retry_count=0)) == "broaden"
    assert route_after_clean(clean_state(candidates=few, retry_count=1)) == "broaden"


def test_route_after_clean_continues_with_thin_evidence_after_last_retry() -> None:
    state = clean_state(candidates=candidates(5), retry_count=config.MAX_BROADEN_RETRIES)
    sends = route_after_clean(state)
    assert isinstance(sends, list)
    assert sum(len(send.arg["postings"]) for send in sends) == 5


def test_route_after_clean_zero_candidates_after_last_retry_goes_to_aggregate() -> None:
    state = clean_state(candidates=[], retry_count=config.MAX_BROADEN_RETRIES)
    assert route_after_clean(state) == "aggregate"


def test_route_after_clean_fans_out_enough_candidates() -> None:
    state = clean_state(candidates=candidates(config.MIN_CANDIDATES), retry_count=0)
    sends = route_after_clean(state)
    assert isinstance(sends, list)
    assert all(isinstance(send, Send) and send.node == "analyse_batch" for send in sends)
    assert all(send.arg["request"].normalised_title == "Data Analyst" for send in sends)


def test_route_after_clean_caps_and_batches_the_freshest() -> None:
    many = candidates(config.MAX_ANALYSE + 50)
    sends = route_after_clean(clean_state(candidates=many, retry_count=0))
    assert isinstance(sends, list)
    batches = [send.arg for send in sends]
    assert len(batches) == config.MAX_ANALYSE // config.BATCH_SIZE
    assert [batch["batch_id"] for batch in batches] == list(range(len(batches)))
    assert all(len(batch["postings"]) <= config.BATCH_SIZE for batch in batches)
    sent = [posting for batch in batches for posting in batch["postings"]]
    assert len(sent) == config.MAX_ANALYSE
    newest_left_out = max(p.created for p in many if p not in sent)
    assert min(p.created for p in sent) >= newest_left_out
