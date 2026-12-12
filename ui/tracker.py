"""Live step tracker (section 17): the seven steps of a run, each with a short count.

record() folds each streamed node update into a Tracker; tracker_html() draws it. The node
path the Tracker keeps is also the first half of the Decision trail panel (section 25 #2).
"""

import html
import math
from dataclasses import dataclass, field
from typing import Any

from scout import config
from scout.render import count

STEPS = ("Understanding", "Clarifying", "Planning", "Fetching", "Cleaning", "Analysing", "Writing")
NODE_STEPS = {
    "load_prefs": "Understanding",
    "intake": "Understanding",
    "clarify": "Clarifying",
    "plan": "Planning",
    "approve_plan": "Planning",
    "fetch_agent": "Fetching",
    "tools": "Fetching",
    "direct_fetch": "Fetching",
    "broaden": "Fetching",
    "clean": "Cleaning",
    "analyse_batch": "Analysing",
    "aggregate": "Writing",
    "write_brief": "Writing",
    "render": "Writing",
}
WAITING_TEXT = {"Clarifying": "waiting for your answers", "Planning": "waiting for your approval"}
STATUS_TEXT = {"done": "done", "active": "working", "skipped": "skipped", "pending": "waiting"}
# What each step is called while it runs or waits, and once it is done.
STEP_LABELS = {
    "Understanding": ("Understanding the request", "Understood the request"),
    "Clarifying": ("Clarifying with you", "Clarified with you"),
    "Planning": ("Planning the search", "Planned the search"),
    "Fetching": ("Fetching postings from Adzuna", "Fetched postings from Adzuna"),
    "Cleaning": ("Cleaning the data", "Cleaned the data"),
    "Analysing": ("Analysing postings in parallel", "Analysed the postings"),
    "Writing": ("Writing the brief", "Wrote the brief"),
}
CHECK_ICON = (
    '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" '
    'stroke-width="3"><path d="M5 12l5 5 9-10"/></svg>'
)


@dataclass
class Tracker:
    """Everything the tracker shows, kept in session state across pauses."""

    path: list[str] = field(default_factory=list)  # every node, in the order it finished
    details: dict[str, str] = field(default_factory=dict)  # step -> its latest short count
    active: str = STEPS[0]  # the step running now
    waiting: str | None = None  # the step paused for the user, if any
    finished: bool = False
    fetched: int = 0
    matching: int = 0  # Adzuna's count of every match, at least fetched
    batches_total: int = 0
    batches_done: int = 0


def record(tracker: Tracker, node: str, updates: list[dict[str, Any]]) -> None:
    """Add one finished node: its counts, its detail line and the step that runs next."""
    tracker.path.append(node)
    tracker.waiting = None
    for update in updates:
        tracker.fetched += len(update.get("raw_postings", []))
        tracker.matching += sum(counts.total for counts in update.get("search_counts", []))
        if node == "clean":
            tracker.batches_total = batch_count(len(update["candidates"]))
            tracker.batches_done = 0
        if node == "analyse_batch":
            tracker.batches_done += 1
        detail = step_detail(tracker, node, update)
        if detail:
            tracker.details[NODE_STEPS[node]] = detail
    tracker.active = NODE_STEPS.get(next_node(updates) or node, NODE_STEPS[node])
    if tracker.active == "Analysing":
        tracker.details["Analysing"] = batch_text(tracker)


def batch_count(candidates: int) -> int:
    """How many analyse_batch calls clean's router sends for this many candidates."""
    return math.ceil(min(candidates, config.MAX_ANALYSE) / config.BATCH_SIZE)


def batch_text(tracker: Tracker) -> str:
    """'batch 3 / 8'."""
    return f"batch {tracker.batches_done} / {tracker.batches_total}"


def next_node(updates: list[dict[str, Any]]) -> str | None:
    """The node a run note names after its arrow ('clean: ... -> broaden (...)' -> 'broaden')."""
    for update in reversed(updates):
        for note in reversed(update.get("run_notes", [])):
            if " -> " in note:
                return note.rsplit(" -> ", 1)[1].split(" ", 1)[0]
    return None


def step_detail(tracker: Tracker, node: str, update: dict[str, Any]) -> str | None:
    """The short count shown next to a step, from one node's update."""
    if node == "intake" and update.get("request"):
        questions = update.get("pending_questions") or []
        if questions:
            return f"{len(questions)} question(s) to ask"
        request = update["request"]
        return f"{request.normalised_title}, {request.where or request.location_raw}"
    if node == "clarify":
        return f"answers received (round {update['clarify_rounds']})"
    if node == "plan" and update.get("plan"):
        plan = update["plan"]
        return f"{len(plan.title_variants)} titles, last {plan.max_days_old} days"
    if node == "approve_plan":
        return "edit needs fixing" if update.get("plan_error") else "plan approved"
    # A tool call's update streams split by key: its postings first, then its search count.
    if "raw_postings" in update or "search_counts" in update:
        if tracker.matching > tracker.fetched:
            return f"{count(tracker.fetched)} of {count(tracker.matching)} matches fetched"
        return f"{count(tracker.fetched)} postings fetched"
    if node == "broaden":
        return f"{count(tracker.fetched)} fetched, widening (retry {update['retry_count']})"
    if node == "clean":
        return clean_detail(update)
    if node == "analyse_batch":
        return batch_text(tracker)
    if node == "aggregate":
        return f"{count(update['stats'].relevant)} relevant postings"
    if node == "render":
        return "brief ready"
    return None


def clean_detail(update: dict[str, Any]) -> str:
    """'212 kept, 37 duplicates removed'."""
    dropped = update.get("dropped", {})
    duplicates = dropped.get("duplicate id", 0) + dropped.get("duplicate repost", 0)
    return f"{count(len(update['candidates']))} kept, {count(duplicates)} duplicates removed"


def step_status(tracker: Tracker, step: str) -> str:
    """done, active, waiting, skipped or pending."""
    reached = {NODE_STEPS[node] for node in tracker.path}
    if step == tracker.waiting:
        return "waiting"
    if step == tracker.active and not tracker.finished:
        return "active"
    if step in reached:
        return "done"
    if tracker.finished or STEPS.index(step) < STEPS.index(tracker.active):
        return "skipped"
    return "pending"


def tracker_html(tracker: Tracker) -> str:
    """The steps as an ordered list; each status is spelled out, not shown by shape alone."""
    items = []
    for step in STEPS:
        status = step_status(tracker, step)
        detail = WAITING_TEXT.get(step, "") if status == "waiting" else tracker.details.get(step)
        detail = detail or STATUS_TEXT.get(status, "")
        running, done = STEP_LABELS[step]
        mark = CHECK_ICON if status == "done" else ""
        items.append(
            f'<li class="scout-step is-{status}">'
            f'<span class="scout-step-mark" aria-hidden="true">{mark}</span>'
            f'<span class="scout-step-text"><span class="scout-step-name">'
            f"{done if status == 'done' else running}</span>"
            f'<span class="scout-step-detail">{html.escape(detail)}</span>'
            f"{progress_bar(tracker) if step == 'Analysing' and status == 'active' else ''}"
            "</span></li>"
        )
    return f'<ol class="scout-tracker" aria-label="Run progress">{"".join(items)}</ol>'


def progress_bar(tracker: Tracker) -> str:
    """How many analysis batches are done, as a thin bar under the Analysing step."""
    if not tracker.batches_total:
        return ""
    done = min(tracker.batches_done / tracker.batches_total, 1)
    return (
        f'<span class="scout-progress" role="progressbar" aria-valuenow="{tracker.batches_done}" '
        f'aria-valuemin="0" aria-valuemax="{tracker.batches_total}">'
        f'<span style="width: {done:.0%}"></span></span>'
    )
