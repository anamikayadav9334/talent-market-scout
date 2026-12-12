"""plan: turn the parsed request into a SearchPlan (title variants, place, dates, target).

Reads request. Writes plan, plan_error, run_notes.

STUB: builds the plan from simple rules until the structured LLM call in build step 4.
"""

from scout import config
from scout.schemas import SearchPlan
from scout.state import AgentState


async def plan(state: AgentState) -> dict:
    """Plan 3 title variants around the normalised title, in the requested place."""
    request = state["request"]
    assert request is not None, "plan runs only after intake"
    title = request.normalised_title
    country_name = config.SUPPORTED_COUNTRIES.get(request.country_code, ("", ""))[0]
    search_plan = SearchPlan(
        title_variants=[title, f"Senior {title}", f"Junior {title}"],
        where=request.where,
        distance_km=config.CITY_DISTANCE_KM if request.location_scope == "city" else None,
        broader_titles=[title.split()[-1]],
        broader_where=country_name,
    )
    note = f"plan: {len(search_plan.title_variants)} title variants in {request.where or 'all'}"
    return {"plan": search_plan, "plan_error": None, "run_notes": [note]}
