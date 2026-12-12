"""The search_jobs tool the model calls to fetch real postings (section 6).

The arguments give the model real choices (a precise title-only search or a broad one,
excluding wrong job families, a radius), which is what "the model decides how to use the
tools" means. Postings and their counts go straight into state through a Command; the model
only ever sees a one-line summary, so bulk data never enters the conversation (P3).
"""

from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from pydantic import BaseModel, Field

from scout import adzuna
from scout.adzuna import SearchParams


class SearchJobsArgs(BaseModel):
    """Arguments the model fills in for one search."""

    title: str = Field(description="Job title keywords, e.g. 'Data Analyst'.")
    where: str = Field(description="City or region. Empty string for a whole country or remote.")
    country: str = Field(description="Two-letter Adzuna country code, e.g. 'in', 'us', 'gb'.")
    max_days_old: int = Field(description="Only postings from the last N days.")
    max_results: int = Field(description="Most postings to return for this search.")
    distance_km: int | None = Field(
        default=None, description="Radius around a city in km. Leave empty for a region."
    )
    title_only: bool = Field(
        default=False,
        description="True matches words in job titles only (precise). False also matches "
        "descriptions (broad).",
    )
    exclude: str | None = Field(
        default=None,
        description="Space-separated words that must not appear, to drop wrong job families.",
    )
    tool_call_id: Annotated[str, InjectedToolCallId]


@tool(args_schema=SearchJobsArgs)
async def search_jobs(
    title: str,
    where: str,
    country: str,
    max_days_old: int,
    max_results: int,
    tool_call_id: str,
    config: RunnableConfig,
    distance_km: int | None = None,
    title_only: bool = False,
    exclude: str | None = None,
) -> Command:
    """Search real job postings on Adzuna. Make one call per title variant; calls run in parallel.

    Postings go straight into the graph state, not into the conversation; the model only
    sees a one-line summary.
    """
    params = SearchParams(
        title=title,
        where=where,
        country=country,
        max_days_old=max_days_old,
        max_results=max_results,
        distance_km=distance_km,
        title_only=title_only,
        exclude=exclude,
    )
    offline = config.get("configurable", {}).get("offline", False)
    try:
        result = await adzuna.fetch_postings(params, offline=offline)
    except Exception as error:  # degrade, never crash (P5): the run continues with what it has
        message = f"search for '{title}' failed: {error}"
        return Command(
            update={
                "messages": [ToolMessage(message, tool_call_id=tool_call_id, status="error")],
                "errors": [f"search_jobs: {message}"],
            }
        )
    scope = "titles only" if title_only else "titles and descriptions"
    counts = result.counts
    summary = (
        f"{counts.fetched} of {counts.total} postings for '{title}' ({scope}) in "
        f"{where or country.upper()}, last {max_days_old} days"
    )
    return Command(
        update={
            "raw_postings": result.postings,
            "search_counts": [counts],
            "messages": [ToolMessage(summary, tool_call_id=tool_call_id)],
        }
    )
