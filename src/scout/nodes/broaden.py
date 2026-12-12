"""broaden: widen the search when there are too few candidates. No LLM.

Reads plan and retry_count. Writes plan, plan_error, retry_count, run_notes.

STUB: only widens the date range per retry. Build step 5 adds the full ladder
(broader titles and distance on retry 1, broader place on retry 2).
"""

from scout import config
from scout.state import AgentState


async def broaden(state: AgentState) -> dict:
    """Step one rung up the broaden ladder."""
    search_plan = state["plan"]
    assert search_plan is not None, "broaden runs after plan"
    retry = state["retry_count"] + 1
    max_days_old = config.BROADEN_MAX_DAYS_OLD[retry]
    wider = search_plan.model_copy(update={"max_days_old": max_days_old})
    note = f"broaden: retry {retry}, date range widened to {max_days_old} days"
    return {"plan": wider, "plan_error": None, "retry_count": retry, "run_notes": [note]}
