"""write_brief: write the brief's prose around the numbers from aggregate.

Reads stats, request, clarifications, dropped, retry_count, errors. Writes brief, run_notes.

STUB: a fixed template until build step 7 adds the LLM prose, the Python overwrite of
every number and label, and the template fallback.
"""

from datetime import UTC, datetime

from scout.schemas import (
    HiringOutlook,
    Insight,
    MarketBrief,
    Recommendations,
    RunNotes,
    SalaryBand,
)
from scout.state import AgentState


async def write_brief(state: AgentState) -> dict:
    """Build the MarketBrief from MarketStats."""
    stats, request = state["stats"], state["request"]
    assert stats is not None and request is not None, "write_brief runs after aggregate"
    demand_insight = Insight(
        text=f"{stats.relevant} relevant postings were found.",
        confidence=stats.confidence.get("demand", "Low"),
        n_postings=stats.relevant,
        metric_key="demand",
        evidence_ids=stats.evidence_ids.get("demand", []),
    )
    brief = MarketBrief(
        role=request.normalised_title,
        location=request.where or request.location_raw,
        generated_at=datetime.now(UTC),
        summary=f"Stub brief for {request.normalised_title} from {stats.relevant} postings.",
        insights=[demand_insight],
        recommendations=Recommendations(
            job_title=stats.top_titles[0].name if stats.top_titles else request.normalised_title,
            salary_band=SalaryBand(
                low=stats.salary.p25, high=stats.salary.p75, currency=stats.salary.currency
            ),
            lead_skills=[skill.name for skill in stats.skills[:3]],
        ),
        outlook=HiringOutlook(label=stats.outlook_label, reason="Stub reason."),
        run_notes=RunNotes(
            questions_and_answers=state["clarifications"],
            postings_fetched=stats.postings_fetched,
            candidates=stats.candidates,
            relevant=stats.relevant,
            analysed=stats.analysed,
            dropped=state["dropped"],
            retries_used=state["retry_count"],
            assumptions=[],
            errors=state["errors"],
        ),
    )
    return {"brief": brief, "run_notes": ["write_brief: brief written"]}
