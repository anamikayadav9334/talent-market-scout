"""Streamlit entry point (section 17): request form, live step tracker, pause cards, brief view.

Session state holds thread_id, phase (input, paused, done or error), interrupt_payload, the
tracker, the finished result and runs_used. Buttons only queue an action; perform() runs it
here, one asyncio.run per user action, and every resume reuses the same thread_id.
"""

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Any

import streamlit as st
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from scout import config
from scout.graph import build_graph, make_persistence
from scout.state import initial_state
from ui import brief_view, inputs, run
from ui.tracker import Tracker, record, tracker_html

logger = logging.getLogger("scout.app")

STYLES = Path(__file__).parent / "ui" / "styles.css"
SESSION_DEFAULTS: dict[str, Any] = {
    "phase": "input",
    "thread_id": "",
    "interrupt_payload": None,
    "tracker": None,
    "result": None,
    "error": None,
    "error_notes": [],
    "runs_used": 0,
}


@st.cache_resource
def get_graph() -> CompiledStateGraph:
    """Compile the graph once per server, so saved preferences last the server's lifetime."""
    return build_graph(*make_persistence())


def main() -> None:
    """Draw the page, perform any queued action, then show where the run is."""
    st.set_page_config(
        page_title="Talent Market Scout Agent",
        page_icon=":material/travel_explore:",
        layout="centered",
    )
    st.markdown(f"<style>{STYLES.read_text()}</style>", unsafe_allow_html=True)
    graph = get_graph()
    start_session(graph)

    st.title("Talent Market Scout Agent")
    st.caption("A hiring brief for any role and place, built from real job postings.")
    action = st.session_state.pop("action", None)
    # Once a run starts, the form folds away so the tracker and brief sit near the top on a phone.
    if action is None and st.session_state["phase"] == "input":
        request_section(graph)
    else:
        with st.expander("New request", icon=":material/search:"):
            request_section(graph)

    if action is not None:
        perform(graph, action)
    show_phase()


def request_section(graph: CompiledStateGraph) -> None:
    """'Your name', the request form and how many runs are left."""
    st.text_input(
        "Your name (optional)",
        key="user_name",
        max_chars=config.USER_NAME_MAX_CHARS,
        on_change=prefill_currency,
        args=(graph,),
        help="Remembers your salary currency for your next run.",
    )
    inputs.request_form(runs_left())
    show_run_allowance()


def start_session(graph: CompiledStateGraph) -> None:
    """Fill in session defaults once, and pre-fill the saved currency for the current name."""
    for key, value in SESSION_DEFAULTS.items():
        st.session_state.setdefault(key, value)
    if "currency" not in st.session_state:
        prefill_currency(graph)


def user_id() -> str:
    """The name typed in 'Your name', or the shared demo user (section 25 #7)."""
    return st.session_state.get("user_name", "").strip().lower() or config.DEFAULT_USER_ID


def prefill_currency(graph: CompiledStateGraph) -> None:
    """Set the currency field to the one saved for this user, or back to local currency."""
    saved = run.saved_prefs(graph, user_id()).currency
    st.session_state["currency"] = saved or inputs.LOCAL_CURRENCY


def runs_left() -> int:
    """New requests this browser session may still start (section 18 operational notes)."""
    return max(config.RUNS_PER_SESSION - st.session_state["runs_used"], 0)


def show_run_allowance() -> None:
    """Say how many runs are left, and why there is a limit once it is reached."""
    left = runs_left()
    if left == 0:
        st.caption(
            f"This session has used its {config.RUNS_PER_SESSION} runs. The limit keeps the "
            "shared free API quota available for everyone; open the app later to run more."
        )
    else:
        st.caption(f"{left} of {config.RUNS_PER_SESSION} runs left in this session.")


# --- Running the graph -------------------------------------------------------------------------


def perform(graph: CompiledStateGraph, action: tuple[str, Any]) -> None:
    """Start a new run or resume the paused one, streaming the tracker as nodes finish."""
    kind, value = action
    if kind == "start":
        request = new_request(graph)
        if request is None:
            return
        graph_input: Any = initial_state(request, user_id())
    else:
        graph_input = Command(resume=value)
    advance(graph, graph_input)
    st.rerun()


def new_request(graph: CompiledStateGraph) -> str | None:
    """Open a new thread for the typed request, or explain why nothing started."""
    choices = inputs.current_choices()
    if not choices.text.strip():
        st.markdown("Type a role and a place first, for example *Data Analyst, Bangalore*.")
        return None
    if runs_left() == 0:
        return None
    saved_currency = run.saved_prefs(graph, user_id()).currency
    st.session_state.update(
        runs_used=st.session_state["runs_used"] + 1,
        thread_id=str(uuid.uuid4()),
        tracker=Tracker(),
        result=None,
        error=None,
        error_notes=[],
        interrupt_payload=None,
    )
    return inputs.compose_request(choices, saved_currency)


def advance(graph: CompiledStateGraph, graph_input: Any) -> None:
    """Run one user action to the next pause or to END, and store where it stopped."""
    tracker: Tracker = st.session_state["tracker"]
    settings = run.run_config(st.session_state["thread_id"])
    placeholder = st.empty()
    placeholder.markdown(tracker_html(tracker), unsafe_allow_html=True)

    def on_update(node: str, updates: list[dict[str, Any]]) -> None:
        record(tracker, node, updates)
        placeholder.markdown(tracker_html(tracker), unsafe_allow_html=True)

    try:
        pause = asyncio.run(run.stream_run(graph, graph_input, settings, on_update))
        result = None if pause else run.finished_run(graph, settings)
    except Exception as error:
        logger.exception("The run failed")
        st.session_state.update(phase="error", error=plain_error(error))
        st.session_state["error_notes"] = run.run_notes_so_far(graph, settings)
        return
    if pause:
        tracker.waiting = "Clarifying" if "questions" in pause else "Planning"
        st.session_state.update(phase="paused", interrupt_payload=pause)
    else:
        tracker.finished = True
        st.session_state.update(phase="done", result=result, interrupt_payload=None)


def plain_error(error: Exception) -> str:
    """A one-line message a non-developer can read, without a traceback."""
    detail = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
    return f"Something went wrong while building the brief: {detail}"


# --- What the page shows ---------------------------------------------------------------------


def show_phase() -> None:
    """The tracker plus the card or brief for the current phase."""
    phase = st.session_state["phase"]
    tracker: Tracker | None = st.session_state["tracker"]
    if tracker is not None:
        st.markdown(tracker_html(tracker), unsafe_allow_html=True)
    if phase == "paused":
        show_pause(st.session_state["interrupt_payload"], tracker)
    elif phase == "done":
        path = tracker.path if tracker else []
        brief_view.show_brief(st.session_state["result"], path)
    elif phase == "error":
        brief_view.error_card(st.session_state["error"], st.session_state.get("error_notes", []))


def show_pause(payload: dict[str, Any], tracker: Tracker | None) -> None:
    """The clarify card or the plan-approval card, keyed to this run and this pause."""
    pauses_so_far = len(tracker.path) if tracker else 0
    thread_id = st.session_state["thread_id"]
    if "questions" in payload:
        form_key = inputs.answers_form_key(thread_id, pauses_so_far, "clarify")
        inputs.clarify_card(payload["questions"], form_key)
    else:
        form_key = inputs.answers_form_key(thread_id, pauses_so_far, "plan")
        inputs.plan_card(payload, form_key)


main()
