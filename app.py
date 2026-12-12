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
    "request_label": "",  # the request as typed, for the header while its run is open
}
# The request card is drawn only on the first screen. Streamlit forgets a widget's value when
# the widget is not drawn, so these are saved again on every run to outlive the other screens.
KEPT_FIELDS = ("request_text", "seniority", "work_mode", "currency", "user_name")


@st.cache_resource
def get_graph() -> CompiledStateGraph:
    """Compile the graph once per server, so saved preferences last the server's lifetime."""
    return build_graph(*make_persistence())


def main() -> None:
    """Draw the page for the current screen: request, live run, pause, brief or error.

    A queued action runs the graph here, under the header, so the live tracker always draws in
    the same place; the page then reruns to show where the run stopped.
    """
    st.set_page_config(
        page_title="Talent Market Scout Agent",
        page_icon=":material/travel_explore:",
        layout="centered",
    )
    st.markdown(f"<style>{STYLES.read_text()}</style>", unsafe_allow_html=True)
    graph = get_graph()
    start_session(graph)

    action = st.session_state.pop("action", None)
    if action is not None and not ready_to_run(action):
        action = None
    inputs.page_header(header_note(running=action is not None))
    if action is not None:
        perform(graph, action)
    # Each screen is one container in the same place, and the live run view is one element
    # there: it replaces the whole last screen, so none of it lingers, faded, while a run streams.
    with st.container():
        show_phase(graph)


def header_note(running: bool) -> str:
    """The tagline on the request screen; the request itself while its run is open. The brief
    puts its download and New brief buttons there instead."""
    phase = st.session_state["phase"]
    if not running and phase == "input":
        return inputs.TAGLINE
    if not running and phase == "done":
        return ""
    return inputs.request_note(st.session_state["request_label"])


def ready_to_run(action: tuple[str, Any]) -> bool:
    """A new run needs a request and a run left; resuming a paused run needs neither."""
    if action[0] != "start":
        return True
    request = inputs.current_choices().text.strip()
    if not request:
        st.session_state["notice"] = (
            "Type a role and a place first, for example *Data Analyst, Bangalore*."
        )
        return False
    if runs_left() == 0:
        return False
    st.session_state["request_label"] = request
    return True


def request_section(graph: CompiledStateGraph) -> None:
    """The request card ('Your name' included), the example buttons and the runs left.

    'Your name' stays outside the request form: a form field cannot run a callback, and this one
    pre-fills the saved currency as soon as the name is typed.
    """
    left = runs_left()
    with st.container(border=True, key="request_card"):
        inputs.request_form(left)
        st.text_input(
            "Your name (optional, remembers your preferences)",
            key="user_name",
            max_chars=config.USER_NAME_MAX_CHARS,
            on_change=prefill_currency,
            args=(graph,),
        )
        inputs.countries_note()
    inputs.example_buttons(left)
    notice = st.session_state.pop("notice", None)
    if notice:
        st.markdown(notice)
    show_run_allowance()


def start_session(graph: CompiledStateGraph) -> None:
    """Fill in session defaults once, and pre-fill the saved currency for the current name."""
    for key, value in SESSION_DEFAULTS.items():
        st.session_state.setdefault(key, value)
    for key in KEPT_FIELDS:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    if "currency" not in st.session_state:
        prefill_currency(graph)


def user_id() -> str:
    """The name typed in 'Your name', or the shared demo user (section 25 #7)."""
    return st.session_state.get("user_name", "").strip().lower() or config.DEFAULT_USER_ID


def prefill_currency(graph: CompiledStateGraph) -> None:
    """Set the currency field to the one saved for this user, or back to Local."""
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
        graph_input: Any = initial_state(new_request(graph), user_id())
    else:
        graph_input = Command(resume=value)
    advance(graph, graph_input)
    st.rerun()


def new_request(graph: CompiledStateGraph) -> str:
    """Open a new thread for the typed request and return the request text intake reads."""
    choices = inputs.current_choices()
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

    def draw() -> None:
        html = inputs.RUNNING_HEADING + tracker_html(tracker)
        placeholder.markdown(html, unsafe_allow_html=True, anchors=False)

    def on_update(node: str, updates: list[dict[str, Any]]) -> None:
        record(tracker, node, updates)
        draw()

    draw()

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


def show_phase(graph: CompiledStateGraph) -> None:
    """The screen for the current phase: request card, pause card, brief or error card."""
    phase = st.session_state["phase"]
    tracker: Tracker | None = st.session_state["tracker"]
    if phase == "input":
        inputs.hero()
        request_section(graph)
    elif phase == "paused":
        show_pause(st.session_state["interrupt_payload"], tracker)
    elif phase == "done":
        brief_view.show_brief(st.session_state["result"], tracker.path if tracker else [])
    elif phase == "error":
        if tracker is not None:
            st.markdown(tracker_html(tracker), unsafe_allow_html=True)
        brief_view.error_card(st.session_state["error"], st.session_state.get("error_notes", []))
        inputs.new_brief_button()


def show_pause(payload: dict[str, Any], tracker: Tracker | None) -> None:
    """The clarify card or the plan-approval card, keyed to this run and this pause."""
    pauses_so_far = len(tracker.path) if tracker else 0
    thread_id = st.session_state["thread_id"]
    if "questions" in payload:
        form_key = inputs.answers_form_key(thread_id, pauses_so_far, "clarify")
        round_number = tracker.path.count("clarify") + 1 if tracker else 1
        inputs.clarify_card(payload["questions"], form_key, round_number)
    else:
        form_key = inputs.answers_form_key(thread_id, pauses_so_far, "plan")
        inputs.plan_card(payload, form_key)


main()
