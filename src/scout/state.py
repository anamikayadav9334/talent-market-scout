"""AgentState: everything the graph knows during one run (section 5).

Reducers (Annotated fields) exist only where several nodes, parallel batches or repeated
fetch rounds write the same field. Every other field has exactly one writer node.
"""

import operator
from typing import Annotated, TypedDict

from langgraph.graph.message import add_messages

from scout.schemas import (
    QA,
    MarketBrief,
    MarketStats,
    ParsedRequest,
    Posting,
    PostingExtraction,
    SearchCount,
    SearchPlan,
    UserPrefs,
)

# Every Pydantic type stored in AgentState. The checkpointer is given this list explicitly,
# because LangGraph will stop reading unregistered types back from checkpoints in a future
# version, which would break resuming a paused run.
CHECKPOINT_TYPES = (
    UserPrefs,
    ParsedRequest,
    QA,
    SearchPlan,
    Posting,
    SearchCount,
    PostingExtraction,
    MarketStats,
    MarketBrief,
)


class AgentState(TypedDict):
    """Typed state shared by every node. Comments name each field's writer."""

    # input
    raw_request: str
    user_id: str
    prefs: UserPrefs | None  # load_prefs: remembered currency / country for this user

    # understanding
    request: ParsedRequest | None  # intake
    pending_questions: list[str]  # intake: 1-3 questions, most important first
    clarifications: list[QA]  # clarify: every question and answer so far
    clarify_rounds: int  # clarify

    # search
    plan: SearchPlan | None  # plan, approve_plan, broaden
    plan_error: str | None  # plan, approve_plan, broaden
    retry_count: int  # broaden
    messages: Annotated[list, add_messages]  # fetch_agent, tools: audit log only
    raw_postings: Annotated[list[Posting], operator.add]  # tools, direct_fetch: every fetch appends
    search_counts: Annotated[list[SearchCount], operator.add]  # tools, direct_fetch: per search

    # cleaned
    candidates: list[Posting]  # clean: deduped + lenient title filter
    dropped: dict[str, int]  # clean: reason -> count

    # analysis
    extractions: Annotated[list[PostingExtraction], operator.add]  # analyse_batch
    failed_batches: Annotated[list[int], operator.add]  # analyse_batch
    stats: MarketStats | None  # aggregate

    # output
    brief: MarketBrief | None  # write_brief, render (unservable path)
    run_notes: Annotated[list[str], operator.add]  # any node: what it did and why
    errors: Annotated[list[str], operator.add]  # any node: what went wrong


def initial_state(raw_request: str, user_id: str) -> AgentState:
    """Return a complete starting state, so no node ever meets a missing key."""
    return AgentState(
        raw_request=raw_request,
        user_id=user_id,
        prefs=None,
        request=None,
        pending_questions=[],
        clarifications=[],
        clarify_rounds=0,
        plan=None,
        plan_error=None,
        retry_count=0,
        messages=[],
        raw_postings=[],
        search_counts=[],
        candidates=[],
        dropped={},
        extractions=[],
        failed_batches=[],
        stats=None,
        brief=None,
        run_notes=[],
        errors=[],
    )
