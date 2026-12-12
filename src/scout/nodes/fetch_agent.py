"""fetch_agent: the model decides which search_jobs calls to make for the current plan.

Reads plan, request, retry_count, raw_postings, candidates. Writes messages (always exactly one
AIMessage, so the router never reads a stale one), run_notes and, on failure, errors.

Each round sends a fresh two-message prompt: the plan stage plus a one-line summary of earlier
rounds, never the accumulated history (section 0 #10). broaden decides how far to widen; the
model decides which calls to make inside that plan.
"""

import logging
from collections import Counter

from langchain_core.messages import AIMessage

from scout import config, llm, prompts
from scout.routing import route_after_fetch_agent
from scout.schemas import ParsedRequest, SearchPlan
from scout.state import AgentState

logger = logging.getLogger(__name__)


async def fetch_agent(state: AgentState) -> dict:
    """Ask the model for this round's searches as parallel tool calls."""
    search_plan, request = state["plan"], state["request"]
    assert search_plan is not None and request is not None, "fetch_agent runs after plan"
    round_number = state["retry_count"] + 1
    stage = {
        "round": round_number,
        "country": request.country_code,
        "where_aliases": request.where_aliases,
        "plan": search_plan.model_dump(),
        "earlier_rounds": earlier_rounds(state),
    }
    errors = []
    try:
        response = await llm.get_tool_model().ainvoke(prompts.fetch_agent_messages(stage))
    except Exception as error:
        logger.warning("fetch_agent model call failed: %s", error)
        errors.append(f"fetch_agent: the models were unavailable ({error})")
        response = AIMessage(content="")

    message = guard_tool_calls(response, request, search_plan)
    next_step = route_after_fetch_agent({**state, "messages": [message]})
    searches = "; ".join(describe_call(call["args"]) for call in message.tool_calls)
    note = f"fetch_agent: round {round_number}, model chose {searches or 'no searches'}"
    return {"messages": [message], "run_notes": [f"{note} -> {next_step}"], "errors": errors}


def guard_tool_calls(
    response: AIMessage, request: ParsedRequest, search_plan: SearchPlan
) -> AIMessage:
    """Keep the model's search choices but pin the country and cap the result count."""
    calls = []
    for call in response.tool_calls:
        if call["name"] != "search_jobs":
            continue
        args = dict(call["args"])
        args["country"] = request.country_code
        requested = int(args.get("max_results") or search_plan.target_count)
        args["max_results"] = max(1, min(requested, search_plan.target_count))
        calls.append({**call, "args": args})
    return AIMessage(content=response.text, tool_calls=calls)


def earlier_rounds(state: AgentState) -> list[str]:
    """One line about what earlier rounds found, so the model can widen sensibly."""
    if state["retry_count"] == 0:
        return []
    per_title = Counter(posting.source_query for posting in state["raw_postings"])
    found = ", ".join(f"'{title}': {count}" for title, count in per_title.items())
    return [
        f"Earlier searches found {found or 'nothing'}. After cleaning there were "
        f"{len(state['candidates'])} candidates; at least {config.MIN_CANDIDATES} are needed."
    ]


def describe_call(args: dict) -> str:
    """'Data Analyst' in Bangalore (titles only), for the decision trail."""
    scope = "titles only" if args.get("title_only") else "broad"
    return f"'{args.get('title')}' in {args.get('where') or args.get('country')} ({scope})"
