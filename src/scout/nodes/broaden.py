"""broaden: widen the search when there are too few candidates. No LLM.

Reads plan, request and retry_count. Writes plan, plan_error, retry_count, run_notes.

The ladder is fixed (section 6 and 19), so how far the search widens never depends on a
model:
  retry 1: add broader_titles, drop seniority words, 60 days, wider radius around a city
  retry 2: broader_where (state or country), no radius, 90 days
fetch_agent then decides which calls to make inside the wider plan.
"""

import re

from scout.config import (
    BROADEN_DISTANCE_KM,
    BROADEN_MAX_DAYS_OLD,
    MAX_TITLE_VARIANTS,
    MIN_TITLE_VARIANTS,
    SENIORITY_WORDS,
)
from scout.nodes.plan import add_title
from scout.schemas import ParsedRequest, SearchPlan
from scout.state import AgentState

SENIORITY_PATTERN = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(word) for word in SENIORITY_WORDS) + r")\.?(?!\w)",
    re.IGNORECASE,
)
EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")  # left behind by "Analyst (Senior)"


async def broaden(state: AgentState) -> dict:
    """Step one rung up the ladder and say exactly what changed."""
    search_plan = state["plan"]
    request = state["request"]
    assert search_plan is not None and request is not None, "broaden runs after plan"
    retry = state["retry_count"] + 1
    if retry == 1:
        wider, changes = widen_titles_and_radius(search_plan, request)
    else:
        wider, changes = widen_place(search_plan, request)
    note = f"broaden: retry {retry}, {'; '.join(changes)} -> fetch_agent"
    return {"plan": wider, "plan_error": None, "retry_count": retry, "run_notes": [note]}


def widen_titles_and_radius(
    search_plan: SearchPlan, request: ParsedRequest
) -> tuple[SearchPlan, list[str]]:
    """Retry 1: broader titles, no seniority words, a longer date range, a wider radius."""
    titles = broader_title_list(search_plan, request)
    max_days_old = BROADEN_MAX_DAYS_OLD[1]
    changes = [f"titles {', '.join(titles)}", f"last {max_days_old} days"]
    update: dict = {"title_variants": titles, "max_days_old": max_days_old}
    if search_plan.distance_km is not None and search_plan.where:
        distance = max(search_plan.distance_km, BROADEN_DISTANCE_KM)
        update["distance_km"] = distance
        changes.append(f"{distance} km around {search_plan.where}")
    return SearchPlan.model_validate({**search_plan.model_dump(), **update}), changes


def widen_place(search_plan: SearchPlan, request: ParsedRequest) -> tuple[SearchPlan, list[str]]:
    """Retry 2: the state or the whole country, no radius, a 90-day range."""
    where = search_plan.broader_where.strip()
    max_days_old = BROADEN_MAX_DAYS_OLD[2]
    area = where or f"all of {request.country_code.upper()}"
    update = {"where": where, "distance_km": None, "max_days_old": max_days_old}
    changes = [f"area widened to {area}", f"last {max_days_old} days"]
    return SearchPlan.model_validate({**search_plan.model_dump(), **update}), changes


def broader_title_list(search_plan: SearchPlan, request: ParsedRequest) -> list[str]:
    """Main title, then the broader titles, then the other variants; no seniority words.

    The broader titles come before the narrow variants so the cap of four never cuts the
    titles that make this a wider search. The original titles go last, only as padding to
    keep at least two.
    """
    remote = request.location_scope == "remote"
    main, *others = search_plan.title_variants
    ordered = [main, *search_plan.broader_titles, *others]
    titles: list[str] = []
    for title in ordered:
        add_title(titles, without_seniority(title), remote)
    for title in ordered:
        if len(titles) >= MIN_TITLE_VARIANTS:
            break
        add_title(titles, title, remote)
    return titles[:MAX_TITLE_VARIANTS]


def without_seniority(title: str) -> str:
    """'Senior Data Analyst' -> 'Data Analyst', so every level of the role is found."""
    stripped = SENIORITY_PATTERN.sub(" ", title)
    stripped = EMPTY_BRACKETS.sub(" ", stripped)
    return " ".join(stripped.split()).strip(" -,/|")
