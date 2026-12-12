"""clean: remove duplicate postings and obvious mismatches. No LLM, no salary work.

Reads raw_postings (every round so far). Writes candidates, dropped, run_notes.

STUB: dedupes by id only. Build step 5 adds the fingerprint dedupe and the lenient fuzzy
title filter.
"""

from scout.state import AgentState


async def clean(state: AgentState) -> dict:
    """Keep the first posting for each id."""
    raw_postings = state["raw_postings"]
    unique = {}
    for posting in raw_postings:
        unique.setdefault(posting.id, posting)
    candidates = list(unique.values())
    duplicates = len(raw_postings) - len(candidates)
    note = (
        f"clean: {len(raw_postings)} fetched, {duplicates} duplicates removed, "
        f"{len(candidates)} candidates"
    )
    return {"candidates": candidates, "dropped": {"duplicate": duplicates}, "run_notes": [note]}
