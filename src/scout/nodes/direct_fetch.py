"""direct_fetch: fetch every plan title variant without the model. No LLM.

The fallback when fetch_agent made no tool calls, so the run still gets data.
Reads plan and request. Writes raw_postings and run_notes.

STUB: returns stub postings until build step 4 calls adzuna.py.
"""

from scout import stub_data
from scout.state import AgentState


async def direct_fetch(state: AgentState) -> dict:
    """Search each title variant once, exactly as planned."""
    search_plan, request = state["plan"], state["request"]
    assert search_plan is not None and request is not None, "direct_fetch runs after plan"
    postings = []
    for title in search_plan.title_variants:
        postings += stub_data.fake_postings(
            title, search_plan.where, request.country_code, search_plan.target_count
        )
    note = f"direct_fetch: model made no tool calls; fetched {len(postings)} postings directly"
    return {"raw_postings": postings, "run_notes": [note]}
