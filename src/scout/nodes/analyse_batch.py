"""analyse_batch: read one batch of postings (one LLM call per batch, batches in parallel).

Input is the Send payload BatchInput (batch_id, postings, request), not the full AgentState.
Writes extractions, failed_batches, run_notes and errors, all of which have reducers because
batches run in parallel.

Failure ladder: llm.get_structured already retries the primary model and then tries the
fallback; if both fail, the batch id goes into failed_batches and the run continues. Rows
whose posting_id is not in this batch are dropped (hallucination guard); postings the model
skipped count as not analysed.
"""

import logging

from scout import llm, prompts
from scout.schemas import BatchExtraction, BatchInput, Posting, PostingExtraction

logger = logging.getLogger(__name__)


async def analyse_batch(batch: BatchInput) -> dict:
    """Extract relevance, seniority, skills and pay period for each posting in the batch."""
    batch_id, postings = batch["batch_id"], batch["postings"]
    try:
        model = llm.get_structured(BatchExtraction)
        answer = await model.ainvoke(prompts.analyse_messages(batch["request"], postings))
    except Exception as error:
        logger.warning("analyse_batch %s failed: %s", batch_id, error)
        return {
            "failed_batches": [batch_id],
            "run_notes": [f"analyse_batch {batch_id}: failed, {len(postings)} postings skipped"],
            "errors": [f"analyse_batch {batch_id}: both models failed ({error})"],
        }

    extractions, unknown = keep_rows_for_batch(answer.extractions, postings)
    relevant = sum(row.relevant for row in extractions)
    note = (
        f"analyse_batch {batch_id}: {len(extractions)} of {len(postings)} analysed, "
        f"{relevant} relevant"
    )
    if unknown:
        note += f", {unknown} rows with unknown ids ignored"
    return {"extractions": extractions, "run_notes": [note]}


def keep_rows_for_batch(
    rows: list[PostingExtraction], postings: list[Posting]
) -> tuple[list[PostingExtraction], int]:
    """Keep one row per posting in this batch; count rows that name any other id."""
    batch_ids = {posting.id for posting in postings}
    kept: dict[str, PostingExtraction] = {}
    unknown = 0
    for row in rows:
        if row.posting_id not in batch_ids:
            unknown += 1
        else:
            kept.setdefault(row.posting_id, row)
    return list(kept.values()), unknown
