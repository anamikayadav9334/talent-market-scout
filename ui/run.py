"""Run the graph for the web app: stream each finished node, stop at a pause, read the result.

No Streamlit calls here, so the same functions are tested with plain pytest. app.py calls
stream_run once per user action inside asyncio.run (section 22, alignment rule 3).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from scout import config
from scout.nodes.load_prefs import PREFS_KEY, prefs_namespace
from scout.schemas import MarketBrief, MarketStats, Posting, UserPrefs

INTERRUPT_KEY = "__interrupt__"  # where a pause appears in a streamed update

# Called with the node's name and its state updates, as soon as the node finishes.
UpdateHandler = Callable[[str, list[dict[str, Any]]], None]


@dataclass
class FinishedRun:
    """What the brief view needs from a run that reached END."""

    brief: MarketBrief
    stats: MarketStats | None  # None on the unservable path (unsupported country)
    postings: dict[str, Posting]  # every candidate, by id, for evidence links
    relevance: dict[str, bool]  # posting id -> the model's verdict, for every analysed posting
    local_currency: str  # the currency Adzuna states salaries in for this country
    trail: list[str]  # run notes in order: the decision trail


def run_config(thread_id: str) -> RunnableConfig:
    """The config for every action in one run. Plan approval follows config.py's flag."""
    return {
        "configurable": {"thread_id": thread_id},
        "max_concurrency": config.ANALYSE_MAX_CONCURRENCY,
    }


async def stream_run(
    graph: CompiledStateGraph, graph_input: Any, settings: RunnableConfig, on_update: UpdateHandler
) -> dict[str, Any] | None:
    """Stream one user action. Returns the pause payload, or None when the run reached END."""
    pause = None
    async for part in graph.astream(graph_input, settings, stream_mode="updates", version="v2"):
        for node, update in part["data"].items():
            if node == INTERRUPT_KEY:
                pause = update[0].value
            else:
                on_update(node, as_updates(update))
    return pause


def as_updates(update: Any) -> list[dict[str, Any]]:
    """A node's update as a list of dicts: the tool node sends one per tool call."""
    if isinstance(update, dict):
        return [update]
    if isinstance(update, list | tuple):
        return [item for item in update if isinstance(item, dict)]
    return []


def finished_run(graph: CompiledStateGraph, settings: RunnableConfig) -> FinishedRun:
    """Read the final state of a run that reached END."""
    values = graph.get_state(settings).values
    country = config.SUPPORTED_COUNTRIES.get(values["request"].country_code)
    return FinishedRun(
        brief=values["brief"],
        stats=values["stats"],
        postings={posting.id: posting for posting in values["candidates"]},
        relevance={row.posting_id: row.relevant for row in values["extractions"]},
        local_currency=country[1] if country else values["request"].currency,
        trail=list(values["run_notes"]),
    )


def run_notes_so_far(graph: CompiledStateGraph, settings: RunnableConfig) -> list[str]:
    """The run notes saved before something went wrong, for the error card (none if the run
    failed before its first checkpoint)."""
    return list(graph.get_state(settings).values.get("run_notes", []))


def saved_prefs(graph: CompiledStateGraph, user_id: str) -> UserPrefs:
    """The preferences render saved for this user, so the form can pre-fill them."""
    item = graph.store.get(prefs_namespace(user_id), PREFS_KEY)
    return UserPrefs.model_validate(item.value) if item else UserPrefs()
