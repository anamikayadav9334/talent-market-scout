"""direct_fetch: search every plan title variant without the model. No LLM.

The fallback when fetch_agent made no tool calls, so the run still gets data. Reads plan and
request. Writes raw_postings, search_counts, run_notes and, for failed searches, errors.
"""

import asyncio
import math

from langchain_core.runnables import RunnableConfig

from scout import adzuna
from scout.adzuna import SearchParams
from scout.schemas import ParsedRequest, SearchPlan
from scout.state import AgentState


async def direct_fetch(state: AgentState, config: RunnableConfig) -> dict:
    """Run the planned searches concurrently, exactly as planned, keeping whatever succeeds."""
    search_plan, request = state["plan"], state["request"]
    assert search_plan is not None and request is not None, "direct_fetch runs after plan"
    offline = config.get("configurable", {}).get("offline", False)
    searches = planned_searches(search_plan, request)
    results = await asyncio.gather(
        *(adzuna.fetch_postings(search, offline=offline) for search in searches),
        return_exceptions=True,
    )
    postings, counts, errors = [], [], []
    for search, result in zip(searches, results, strict=True):
        if isinstance(result, BaseException):
            errors.append(f"direct_fetch: search for '{search.title}' failed: {result}")
        else:
            postings += result.postings
            counts.append(result.counts)
    note = (
        f"direct_fetch: the model made no searches, so all {len(searches)} planned titles "
        f"were searched directly: {len(postings)} postings -> clean"
    )
    return {
        "raw_postings": postings,
        "search_counts": counts,
        "run_notes": [note],
        "errors": errors,
    }


def planned_searches(search_plan: SearchPlan, request: ParsedRequest) -> list[SearchParams]:
    """One search per title variant, sharing the target count between them."""
    per_title = math.ceil(search_plan.target_count / len(search_plan.title_variants))
    exclude = " ".join(search_plan.exclude_terms) or None
    return [
        SearchParams(
            title=title,
            where=search_plan.where,
            country=request.country_code,
            max_days_old=search_plan.max_days_old,
            max_results=per_title,
            distance_km=search_plan.distance_km,
            exclude=exclude,
        )
        for title in search_plan.title_variants
    ]
