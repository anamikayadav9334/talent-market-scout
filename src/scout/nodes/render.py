"""render: finish the run. No LLM.

Reads brief, request, clarifications, candidates, run_notes, user_id.
Writes brief (unservable path only), run_notes and, if files cannot be written, errors.

Writes brief.json, brief.md and questions.md to the run's output folder: the run config's
`output_dir`, else output/<role>-<place>-<thread>. Saves the preferences the user stated
to the Store for their next run. On the unservable path (unsupported country after the
clarify cap) it first builds a short brief that explains why and what to try instead.
"""

import logging
import re
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore

from scout.config import OUTPUT_DIR, SUPPORTED_COUNTRIES
from scout.nodes.load_prefs import PREFS_KEY, prefs_namespace
from scout.render import brief_json, brief_markdown
from scout.schemas import (
    QA,
    HiringOutlook,
    MarketBrief,
    ParsedRequest,
    Recommendations,
    RunNotes,
    SalaryBand,
    UserPrefs,
)
from scout.state import AgentState

logger = logging.getLogger(__name__)

THREAD_ID_CHARS = 8  # enough of the thread id to keep two runs of one request apart


async def render(state: AgentState, config: RunnableConfig, *, store: BaseStore) -> dict:
    """Write the brief files, remember the user's preferences, return the finished brief."""
    request = state["request"]
    assert request is not None, "render runs after intake"
    update: dict = {}
    brief = state["brief"]
    if brief is None:
        brief = unservable_brief(request, state)
        update["brief"] = brief
    else:
        await save_prefs(store, state["user_id"], request)

    folder = output_folder(config, request)
    note = f"render: brief written to {folder}"
    trail = [*state["run_notes"], note]
    postings = {posting.id: posting for posting in state["candidates"]}
    try:
        write_files(folder, brief, brief_markdown(brief, postings, trail), state["clarifications"])
    except OSError as error:
        logger.warning("render could not write files: %s", error)
        note = "render: brief ready, but the files could not be written"
        update["errors"] = [f"render: could not write the brief files ({error})"]
    return {**update, "run_notes": [note]}


def output_folder(config: RunnableConfig, request: ParsedRequest) -> Path:
    """The run's output_dir, or output/<role>-<place>-<first characters of the thread id>."""
    configurable = config.get("configurable", {})
    if configurable.get("output_dir"):
        return Path(configurable["output_dir"])
    thread = str(configurable.get("thread_id", "run"))[:THREAD_ID_CHARS]
    place = request.where or request.location_raw or request.country_code
    return OUTPUT_DIR / f"{slug(request.normalised_title)}-{slug(place)}-{thread}"


def slug(text: str) -> str:
    """'Data Analyst' -> 'data-analyst'."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "run"


def write_files(folder: Path, brief: MarketBrief, markdown: str, answers: list[QA]) -> None:
    """brief.json, brief.md and questions.md in one folder."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.json").write_text(brief_json(brief) + "\n")
    (folder / "brief.md").write_text(markdown)
    (folder / "questions.md").write_text(questions_markdown(answers))


def questions_markdown(answers: list[QA]) -> str:
    """The questions the agent asked and the answers given, or a note that none were asked."""
    lines = ["# Questions asked", ""]
    if not answers:
        lines.append("None asked: the request was clear enough to search straight away.")
    for number, qa in enumerate(answers, start=1):
        lines += [f"{number}. **{qa.question}**", f"   Answer: {qa.answer or '(no answer)'}"]
    return "\n".join(lines) + "\n"


async def save_prefs(store: BaseStore, user_id: str, request: ParsedRequest) -> None:
    """Remember the country, and the currency only if the user chose one that is not the
    country's own, so load_prefs can offer both as defaults next time."""
    country_currency = SUPPORTED_COUNTRIES[request.country_code][1]
    prefs = UserPrefs(
        currency=request.currency if request.currency != country_currency else None,
        country_code=request.country_code,
    )
    await store.aput(prefs_namespace(user_id), PREFS_KEY, prefs.model_dump())


def unservable_brief(request: ParsedRequest, state: AgentState) -> MarketBrief:
    """Explain that Adzuna has no data for this country and list the ones it covers."""
    countries = ", ".join(name for name, _ in SUPPORTED_COUNTRIES.values())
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
