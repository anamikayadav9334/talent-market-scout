"""analyse_batch: read one batch of postings (one LLM call per batch, batches in parallel).

Input is the Send payload BatchInput, not the full AgentState. Writes extractions,
failed_batches and run_notes, all of which have reducers because batches run in parallel.

STUB: returns stub extractions until build step 6.
"""

from scout import stub_data
from scout.schemas import BatchInput


async def analyse_batch(batch: BatchInput) -> dict:
    """Extract relevance, seniority, skills and pay period for each posting in the batch."""
    postings = batch["postings"]
    extractions = [
        stub_data.fake_extraction(posting, position) for position, posting in enumerate(postings)
    ]
    note = f"analyse_batch {batch['batch_id']}: {len(postings)} postings analysed"
    return {"extractions": extractions, "run_notes": [note]}
