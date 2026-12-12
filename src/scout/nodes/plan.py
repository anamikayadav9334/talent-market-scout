"""plan: turn the parsed request into a SearchPlan (title variants, place, dates, target).

Reads request and clarifications. Writes plan, plan_error, run_notes and, on failure, errors.

The model chooses title variants, exclusions and the broader fallbacks. Python sets the facts
that come from the request (place, radius, target), so location has one owner (section 19).
If both models fail, a plan built from the normalised title keeps the run going.
"""

import logging

from langchain_core.runnables import RunnableConfig

from scout import llm, prompts
from scout.config import CITY_DISTANCE_KM, MAX_TITLE_VARIANTS, MIN_TITLE_VARIANTS, TARGET_COUNT
from scout.routing import route_after_plan
from scout.schemas import ParsedRequest, SearchPlan
from scout.state import AgentState

logger = logging.getLogger(__name__)


async def plan(state: AgentState, config: RunnableConfig) -> dict:
    """Ask the model for a plan, then pin the request's facts onto it."""
    request = state["request"]
    assert request is not None, "plan runs only after intake"
    errors = []
    try:
        model = llm.get_structured(SearchPlan)
        draft = await model.ainvoke(prompts.plan_messages(request, state["clarifications"]))
    except Exception as error:
        logger.warning("plan model call failed: %s", error)
        errors.append(f"plan: the models were unavailable ({error}); used a simple plan")
        draft = SearchPlan(
            title_variants=[request.normalised_title, f"Senior {request.normalised_title}"],
            where=request.where,
        )

    search_plan = settle_plan(draft, request)
    next_step = route_after_plan(state, config)
    titles = ", ".join(search_plan.title_variants)
    area = search_plan.where or f"all of {request.country_code.upper()}"
    note = f"plan: search {titles} in {area}, last {search_plan.max_days_old} days -> {next_step}"
    return {"plan": search_plan, "plan_error": None, "run_notes": [note], "errors": errors}


def settle_plan(draft: SearchPlan, request: ParsedRequest) -> SearchPlan:
    """Keep the model's title choices; take place, radius and target from the request."""
    is_city = request.location_scope == "city"
    return SearchPlan(
        title_variants=title_variants(draft.title_variants, request),
        exclude_terms=draft.exclude_terms,
        where="" if request.location_scope in ("country", "remote") else request.where,
        distance_km=CITY_DISTANCE_KM if is_city else None,
        max_days_old=draft.max_days_old,
        target_count=TARGET_COUNT,
        broader_titles=draft.broader_titles,
        broader_where=draft.broader_where,
    )


def title_variants(titles: list[str], request: ParsedRequest) -> list[str]:
    """Normalised title first, no duplicates, 2 to 4 titles; remote searches say 'remote'."""
    remote = request.location_scope == "remote"
    unique: list[str] = []
    for title in [request.normalised_title, *titles]:
        add_title(unique, title, remote)
    if len(unique) < MIN_TITLE_VARIANTS:
        add_title(unique, f"Senior {request.normalised_title}", remote)
    return unique[:MAX_TITLE_VARIANTS]


def add_title(titles: list[str], title: str, remote: bool) -> None:
    """Append a title unless it is blank or already there (ignoring case)."""
    title = title.strip()
    if not title:
        return
    if remote and "remote" not in title.lower():
        title = f"{title} remote"
    if title.lower() not in (kept.lower() for kept in titles):
        titles.append(title)
