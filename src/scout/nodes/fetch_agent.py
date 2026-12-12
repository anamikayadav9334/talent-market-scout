"""fetch_agent: the model decides which search_jobs calls to make for the current plan.

Reads plan, request, retry_count. Writes messages (one AIMessage, always, so the router
never reads a stale one) and run_notes.

STUB: emits one search_jobs call per title variant, as the real model is prompted to,
until build step 4 binds the tool to the LLM.
"""

from langchain_core.messages import AIMessage

from scout.state import AgentState


async def fetch_agent(state: AgentState) -> dict:
    """Plan this round's searches as parallel tool calls."""
    search_plan, request = state["plan"], state["request"]
    assert search_plan is not None and request is not None, "fetch_agent runs after plan"
    round_number = state["retry_count"] + 1
    tool_calls = [
        {
            "name": "search_jobs",
            "id": f"round-{round_number}-call-{number}",
            "args": {
                "title": title,
                "where": search_plan.where,
                "country": request.country_code,
                "max_days_old": search_plan.max_days_old,
                "max_results": search_plan.target_count,
                "distance_km": search_plan.distance_km,
                "exclude": " ".join(search_plan.exclude_terms) or None,
            },
        }
        for number, title in enumerate(search_plan.title_variants)
    ]
    note = f"fetch_agent: round {round_number}, {len(tool_calls)} searches requested"
    return {"messages": [AIMessage(content="", tool_calls=tool_calls)], "run_notes": [note]}
