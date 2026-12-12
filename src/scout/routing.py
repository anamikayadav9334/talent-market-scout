"""The five routers: pure functions that read state and name the next node (section 4).

Routers never call an LLM or an API and never write state, so every branch is free,
deterministic and unit-tested. The node before each router writes the reason for the
decision into run_notes.
"""

from typing import Literal

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Send

from scout.config import (
    BATCH_SIZE,
    MAX_ANALYSE,
    MAX_BROADEN_RETRIES,
    MAX_CLARIFY_ROUNDS,
    MIN_CANDIDATES,
    REQUIRE_PLAN_APPROVAL,
)
from scout.schemas import BatchInput, ParsedRequest, Posting
from scout.state import AgentState


def route_after_intake(state: AgentState) -> Literal["plan", "clarify", "render"]:
    """Ask only when needed, at most twice; end with an explanation if still unservable.

    Reads request.is_clear, request.country_supported and clarify_rounds.
    """
    request = state["request"]
    assert request is not None, "intake always writes a request"
    if request.is_clear and request.country_supported:
        return "plan"
    if state["clarify_rounds"] < MAX_CLARIFY_ROUNDS:
        return "clarify"
    if not request.country_supported:
        return "render"
    return "plan"


def route_after_plan(
    state: AgentState, config: RunnableConfig
) -> Literal["approve_plan", "fetch_agent"]:
    """Pause for plan approval only when this run asks for it.

    Reads require_plan_approval from the run config (default in config.py), so the same
    graph runs automatically in tests and with a human in the UI.
    """
    configurable = config.get("configurable", {})
    if configurable.get("require_plan_approval", REQUIRE_PLAN_APPROVAL):
        return "approve_plan"
    return "fetch_agent"


def route_after_approval(state: AgentState) -> Literal["fetch_agent", "approve_plan"]:
    """Send an invalid plan edit back to the approval pause before it wastes API quota.

    Reads plan_error.
    """
    if state["plan_error"]:
        return "approve_plan"
    return "fetch_agent"


def route_after_fetch_agent(state: AgentState) -> Literal["tools", "direct_fetch"]:
    """Run the model's tool calls; if it made none, fetch directly so the run still gets data.

    Reads the last message, which fetch_agent always writes.
    """
    messages = state["messages"]
    last_message = messages[-1] if messages else None
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        return "tools"
    return "direct_fetch"


def route_after_clean(state: AgentState) -> Literal["broaden", "aggregate"] | list[Send]:
    """Broaden when evidence is thin, fan out parallel batches when it is not.

    Reads candidates and retry_count. With zero candidates after the last retry it goes
    straight to aggregate, because zero Sends would leave aggregate waiting forever.
    """
    candidates = state["candidates"]
    if len(candidates) < MIN_CANDIDATES and state["retry_count"] < MAX_BROADEN_RETRIES:
        return "broaden"
    if not candidates:
        return "aggregate"
    request = state["request"]
    assert request is not None, "postings are only fetched after intake"
    return [Send("analyse_batch", batch) for batch in make_batches(candidates, request)]


def make_batches(candidates: list[Posting], request: ParsedRequest) -> list[BatchInput]:
    """Take the freshest MAX_ANALYSE candidates and cut them into batches of BATCH_SIZE."""
    freshest = sorted(candidates, key=lambda posting: posting.created, reverse=True)
    chosen = freshest[:MAX_ANALYSE]
    return [
        BatchInput(batch_id=number, postings=chosen[start : start + BATCH_SIZE], request=request)
        for number, start in enumerate(range(0, len(chosen), BATCH_SIZE))
    ]
