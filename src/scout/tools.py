"""The search_jobs tool the model calls to fetch real postings (section 6).

The arguments are final: they give the model real choices (precise title-only search or a
broad one, excluding wrong job families), which is what "the model decides how to use the
tools" means. The body is a stub until build step 4 connects it to adzuna.py.
"""

from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from pydantic import BaseModel, Field

from scout import stub_data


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
    distance_km: int | None = None,
    title_only: bool = False,
    exclude: str | None = None,
) -> Command:
    """Search real job postings on Adzuna. Make one call per title variant; calls run in parallel.

    Postings go straight into the graph state, not into the conversation; the model only
    sees a one-line summary.
    """
    postings = stub_data.fake_postings(title, where, country, max_results)
    area = where or country.upper()
    summary = f"{len(postings)} postings for '{title}' in {area} (stub data)"
    return Command(
        update={
            "raw_postings": postings,
            "messages": [ToolMessage(summary, tool_call_id=tool_call_id)],
        }
    )
