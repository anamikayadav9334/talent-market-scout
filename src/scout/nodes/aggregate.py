"""aggregate: compute every number and label in the brief. No LLM; the single source of truth.

Reads candidates, extractions, raw_postings, request. Writes stats and run_notes.

STUB: simple counts until build step 6 adds salary.py, skills.py, stats.py and outlook.py.
"""

from scout import stub_data
from scout.state import AgentState


async def aggregate(state: AgentState) -> dict:
    """Merge the batch results into MarketStats."""
    request = state["request"]
    assert request is not None, "aggregate runs after intake"
    stats = stub_data.fake_market_stats(
        candidates=state["candidates"],
        extractions=state["extractions"],
        postings_fetched=len(state["raw_postings"]),
        currency=request.currency,
    )
    note = f"aggregate: {stats.relevant} relevant of {stats.candidates} candidates"
    return {"stats": stats, "run_notes": [note]}
