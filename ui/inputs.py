"""Where the user types: the page header and hero, the request card, the clarify card and the
plan-approval card (section 17 screen flow 1, 3 and 4).

Buttons do not run the graph themselves. Their callbacks put one action in
st.session_state["action"], and app.py performs it at a fixed place on the page, so the live
step tracker always draws in the same spot.
"""

import html
from dataclasses import dataclass
from typing import Any

import streamlit as st

from scout import config

LOCAL_CURRENCY = "Local"
ANY = "Any"  # the seniority and work mode option meaning no preference
SENIORITY_OPTIONS = ["Junior", "Mid", "Senior", "Lead"]
WORK_MODES = ["On-site", "Remote"]
EXAMPLES = ("Software Engineer, Bangalore", "Engineer, Texas")
# The request card's fields, kept while the other screens are shown (see keep_fields)
KEPT_FIELDS = ("request_text", "seniority", "work_mode", "currency", "user_name")
PRODUCT_NAME = "Talent Market Scout Agent"
TAGLINE = "Market briefs from real job postings"
HEADLINE = "Know the market before you hire."
INTRO = (
    "Type a role and a location. The agent reads live postings and returns demand, pay, skills "
    "and a hiring outlook, with the evidence behind every number."
)


@dataclass
class RequestChoices:
    """What the request form holds when a run starts."""

    text: str
    seniority: str | None
    work_mode: str | None
    currency: str  # a currency code, or LOCAL_CURRENCY


# --- Header, hero and request card ----------------------------------------------------------


def page_header(note: str) -> None:
    """The bar across the top of every screen: mark, product name, and a note on the right
    (the tagline, or the request being worked on). The note is escaped here."""
    side = f'<div class="scout-tagline">{html.escape(note)}</div>' if note else ""
    st.markdown(
        '<div class="scout-header"><div class="scout-brand">'
        f'<span class="scout-mark" aria-hidden="true">TS</span>{PRODUCT_NAME}</div>{side}</div>',
        unsafe_allow_html=True,
    )


def request_note(request: str) -> str:
    """'Request: “Engineer, Texas”', for the header while a run is open."""
    return f"Request: \u201c{request}\u201d" if request else ""


def hero() -> None:
    """What the app does, above the request card on the first screen."""
    st.markdown(
        '<div class="scout-hero"><p class="scout-eyebrow">New brief</p>'
        f'<h1>{HEADLINE}</h1><p class="scout-intro">{INTRO}</p></div>',
        unsafe_allow_html=True,
        anchors=False,
    )


def request_form(runs_left: int) -> None:
    """The request field and the Scout button, then seniority, work mode and currency.

    Only the field and the button are a form, so Enter starts a run. The dropdowns sit outside
    it and keep their value as soon as it changes, so the example buttons use them too.
    """
    with (
        st.form("request_form", border=False, enter_to_submit=True),
        st.container(horizontal=True, vertical_alignment="bottom", key="request_row"),
    ):
        st.text_input(
            "Hiring request",
            key="request_text",
            max_chars=config.REQUEST_FIELD_CHARS,
            placeholder="e.g. Data Analyst, Bangalore",
        )
        st.form_submit_button(
            "Scout the market",
            type="primary",
            key="build",
            icon=":material/arrow_forward:",
            icon_position="right",
            disabled=runs_left == 0,
            on_click=queue_start,
        )
    # "Any" is a real option rather than None: a saved None would show as no choice at all.
    seniority, work_mode, currency = st.columns(3)
    seniority.selectbox("Seniority", [ANY, *SENIORITY_OPTIONS], key="seniority")
    work_mode.selectbox("Work mode", [ANY, *WORK_MODES], key="work_mode")
    currency.selectbox("Currency", currency_options(), key="currency")


def countries_note() -> None:
    """Where Adzuna has job data, under the request card's fields."""
    st.markdown(
        f'<p class="scout-note">Supported countries: {country_names()}.</p>',
        unsafe_allow_html=True,
    )


def example_buttons(runs_left: int) -> None:
    """'Try' and one button per example request, under the request card."""
    with st.container(horizontal=True, vertical_alignment="center", key="examples"):
        st.markdown('<span class="scout-try">Try</span>', unsafe_allow_html=True, width="content")
        for number, example in enumerate(EXAMPLES):
            st.button(
                example,
                key=f"example_{number}",
                disabled=runs_left == 0,
                on_click=use_example,
                args=(example,),
            )


def country_names() -> str:
    """'Austria, Australia, ... and the United States', for the hint under the field."""
    names = [name for name, _ in config.SUPPORTED_COUNTRIES.values()]
    return f"{', '.join(names[:-1])} and {names[-1]}"


def currency_options() -> list[str]:
    """Local first, then every currency the FX table can convert to."""
    return [LOCAL_CURRENCY, *config.FX_UNITS_PER_USD]


RUNNING_HEADING = (
    '<div class="scout-hero is-compact"><p class="scout-eyebrow">Working · about a minute</p>'
    "<h1>Reading the market for you.</h1></div>"
)  # drawn with the live tracker, above it, while a run streams


def keep_fields() -> None:
    """Save the request card's fields again, so they outlive a run that does not draw the card.

    Streamlit forgets a widget's value on a run that does not draw it. A saved value is also sent
    back to the browser, which would wipe a request typed but not yet sent, so the request screen
    itself never calls this.
    """
    for key in KEPT_FIELDS:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def start_over() -> None:
    """New brief button: back to the request card, which shows what was typed in it."""
    st.session_state.update(
        phase="input", interrupt_payload=None, tracker=None, result=None, error=None, error_notes=[]
    )
    keep_fields()  # the browser dropped these fields with the last screen: send them back


def queue_start() -> None:
    """Build button: start a new run with what the form holds."""
    st.session_state["action"] = ("start", None)


def use_example(example: str) -> None:
    """Example button: put the example in the field, then start."""
    st.session_state["request_text"] = example
    st.session_state["action"] = ("start", None)


def current_choices() -> RequestChoices:
    """Read the form's values from session state."""
    state = st.session_state
    return RequestChoices(
        text=state.get("request_text", ""),
        seniority=preference(state.get("seniority")),
        work_mode=preference(state.get("work_mode")),
        currency=state.get("currency") or LOCAL_CURRENCY,
    )


def preference(option: str | None) -> str | None:
    """A dropdown choice, or None for 'Any'."""
    return None if option in (None, ANY) else option


def compose_request(choices: RequestChoices, saved_currency: str | None) -> str:
    """'Data Analyst, Bangalore. Seniority: senior. Remote roles only. Salaries in USD.'

    The dropdown choices are written into the request text, so intake stays the one place that
    reads a request (section 19). The local currency is spelled out only when a saved currency
    would otherwise apply, so choosing it really switches back.
    """
    parts = [choices.text.strip().rstrip(".")]
    if choices.seniority:
        parts.append(f"Seniority: {choices.seniority.lower()}")
    if choices.work_mode:
        parts.append(f"{choices.work_mode} roles only")
    if choices.currency != LOCAL_CURRENCY:
        parts.append(f"Salaries in {choices.currency}")
    elif saved_currency:
        parts.append("Salaries in the local currency")
    return ". ".join(parts) + ("." if len(parts) > 1 else "")


# --- Pause cards ----------------------------------------------------------------------------

NUMBER_WORDS = ("One", "Two", "Three", "Four", "Five")


def pause_heading(waiting_for: str, title: str, intro: str) -> None:
    """The paused pill, the question in large type and one line on why it matters."""
    st.markdown(
        '<div class="scout-hero is-compact"><p class="scout-paused">'
        '<svg aria-hidden="true" viewBox="0 0 24 24" width="14" height="14" fill="none" '
        'stroke="currentColor" stroke-width="2"><rect x="6" y="5" width="4" height="14"/>'
        f'<rect x="14" y="5" width="4" height="14"/></svg>Paused · waiting for {waiting_for}</p>'
        f'<h1>{html.escape(title)}</h1><p class="scout-intro">{html.escape(intro)}</p></div>',
        unsafe_allow_html=True,
        anchors=False,
    )


def questions_title(number: int) -> str:
    """'Two quick questions before I search.'"""
    amount = NUMBER_WORDS[number - 1] if 0 < number <= len(NUMBER_WORDS) else str(number)
    noun = "question" if number == 1 else "questions"
    return f"{amount} quick {noun} before I search."


def clarify_card(questions: list[str], form_key: str, round_number: int) -> None:
    """One numbered field per question and a Continue button that resumes the paused run."""
    pause_heading(
        "you",
        questions_title(len(questions)),
        "Your answers keep the numbers accurate. Short answers are fine.",
    )
    keys = [f"{form_key}_answer_{number}" for number in range(len(questions))]
    with st.container(border=True, key="clarify_card"), st.form(form_key, border=False):
        for number, (question, key) in enumerate(zip(questions, keys, strict=True), start=1):
            if number > 1:
                st.markdown('<hr class="scout-rule">', unsafe_allow_html=True)
            st.text_input(f"{number}. {question}", key=key)
        with st.container(horizontal=True, vertical_alignment="center", key="clarify_footer"):
            st.markdown(
                '<span class="scout-hint">If a point stays unclear, the agent uses a safe '
                "default and notes it in the brief.</span>",
                unsafe_allow_html=True,
                width="stretch",
            )
            st.form_submit_button(
                "Continue",
                type="primary",
                key=f"{form_key}_continue",
                icon=":material/arrow_forward:",
                icon_position="right",
                on_click=queue_answers,
                args=(keys,),
            )
    st.markdown(
        f'<p class="scout-note">Round {round_number} of {config.MAX_CLARIFY_ROUNDS} · the run '
        "resumes from this exact point</p>",
        unsafe_allow_html=True,
    )
    new_brief_button()


def new_brief_button() -> None:
    """Leave a paused or failed run and go back to the request card."""
    st.button("New brief", key="new_brief", on_click=start_over)


def queue_answers(keys: list[str]) -> None:
    """Continue button: resume with the answers, in question order."""
    answers = [st.session_state.get(key, "").strip() for key in keys]
    st.session_state["action"] = ("resume", answers)


# --- Plan-approval card ----------------------------------------------------------------------


def plan_card(payload: dict[str, Any], form_key: str) -> None:
    """The proposed search plan, editable: approve it as is, or search with the edits."""
    plan = payload["plan"]
    pause_heading(
        "your approval",
        "Check the search plan.",
        "Approve it as it is, or change the titles, place or date range first.",
    )
    with st.container(border=True, key="plan_card"):
        if payload.get("error"):
            st.markdown(
                f"<p>The last edit could not be used: {html.escape(payload['error'])}</p>",
                unsafe_allow_html=True,
            )
        with st.form(form_key, border=False):
            st.text_area(
                "Job titles to search, one per line",
                "\n".join(plan["title_variants"]),
                key=f"{form_key}_titles",
            )
            st.text_input(
                "Location",
                plan["where"],
                key=f"{form_key}_where",
                help="Leave empty to search the whole country.",
            )
            st.number_input(
                "Posted in the last (days)",
                min_value=1,
                value=plan["max_days_old"],
                step=1,
                key=f"{form_key}_days",
            )
            with st.container(horizontal=True, wrap=True):
                st.form_submit_button(
                    "Approve",
                    type="primary",
                    key=f"{form_key}_approve",
                    on_click=queue_plan,
                    args=(None, form_key),
                )
                st.form_submit_button(
                    "Search with my edits",
                    key=f"{form_key}_edit",
                    on_click=queue_plan,
                    args=(plan, form_key),
                )
    new_brief_button()


def queue_plan(plan: dict[str, Any] | None, form_key: str) -> None:
    """Approve (plan is None) or send only the fields the user changed."""
    if plan is None:
        st.session_state["action"] = ("resume", {"approved": True})
        return
    edited = {
        "title_variants": st.session_state[f"{form_key}_titles"],
        "where": st.session_state[f"{form_key}_where"],
        "max_days_old": st.session_state[f"{form_key}_days"],
    }
    st.session_state["action"] = ("resume", {"plan": plan_changes(plan, edited)})


def plan_changes(plan: dict[str, Any], edited: dict[str, Any]) -> dict[str, Any]:
    """The edited fields that differ from the plan. Titles come one per line."""
    titles = [line.strip() for line in str(edited["title_variants"]).splitlines() if line.strip()]
    values = {
        "title_variants": titles,
        "where": str(edited["where"]).strip(),
        "max_days_old": int(edited["max_days_old"]),
    }
    return {field: value for field, value in values.items() if value != plan[field]}


def answers_form_key(thread_id: str, round_number: int, kind: str) -> str:
    """A form key unique to this run and pause, so old answers never carry over."""
    return f"{kind}_{thread_id[:8]}_{round_number}"
