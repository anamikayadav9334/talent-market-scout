"""render: finish the run. No LLM.

Reads brief, request, clarifications. Writes brief (unservable path only) and run_notes.
On the unservable path (unsupported country after the clarify cap) it builds a short brief
that explains why and what to try instead.

STUB: build step 7 adds brief.json and brief.md and saves preferences to the Store.
"""

from datetime import UTC, datetime

from scout import config
from scout.schemas import (
    HiringOutlook,
    MarketBrief,
    ParsedRequest,
    Recommendations,
    RunNotes,
    SalaryBand,
)
from scout.state import AgentState


async def render(state: AgentState) -> dict:
    """Return the finished brief, building the unservable one if needed."""
    if state["brief"] is not None:
        return {"run_notes": ["render: brief ready"]}
    request = state["request"]
    assert request is not None, "render runs after intake"
    brief = unservable_brief(request, state)
    return {"brief": brief, "run_notes": ["render: request could not be served"]}


def unservable_brief(request: ParsedRequest, state: AgentState) -> MarketBrief:
    """Explain that Adzuna has no data for this country and list the ones it covers."""
    countries = ", ".join(name for name, _ in config.SUPPORTED_COUNTRIES.values())
    return MarketBrief(
        role=request.normalised_title,
        location=request.location_raw,
        generated_at=datetime.now(UTC),
        summary=(
            f"No brief could be made: the job data source has no postings for "
            f"{request.location_raw}. Try one of these countries: {countries}."
        ),
        insights=[],
        recommendations=Recommendations(
            job_title=request.normalised_title,
            salary_band=SalaryBand(low=None, high=None, currency=request.currency),
            lead_skills=[],
        ),
        outlook=HiringOutlook(label="Favourable", reason="No postings, so no evidence either way."),
        run_notes=RunNotes(
            questions_and_answers=state["clarifications"],
            postings_fetched=0,
            candidates=0,
            relevant=0,
            analysed=0,
            dropped={},
            retries_used=0,
            assumptions=[],
            errors=state["errors"],
        ),
    )
