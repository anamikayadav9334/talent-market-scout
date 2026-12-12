"""intake: turn the raw request and any answers into a ParsedRequest and pending questions.

Reads raw_request, clarifications and prefs. Writes request, pending_questions, run_notes.
Questions are produced here, not in clarify, because a resumed node re-runs from its first
line and clarify must have no side effects before interrupt().

STUB: a small lookup table stands in for the structured LLM call until build step 4.
"""

from scout import config, stub_data
from scout.state import AgentState


async def intake(state: AgentState) -> dict:
    """Parse the request and list at most MAX_QUESTIONS questions, most important first."""
    request, ambiguities = stub_data.parse_request(state["raw_request"], state["clarifications"])
    questions = [ambiguity.question for ambiguity in ambiguities][: config.MAX_QUESTIONS]
    if request.is_clear and request.country_supported:
        note = f"intake: clear request for {request.normalised_title} in {request.location_raw}"
    else:
        topics = ", ".join(ambiguity.topic for ambiguity in ambiguities)
        note = f"intake: unclear ({topics}); {len(questions)} question(s) prepared"
    return {"request": request, "pending_questions": questions, "run_notes": [note]}
