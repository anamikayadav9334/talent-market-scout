"""Where the user types: the request form, the clarify card and the plan-approval card
(section 17 screen flow 1, 3 and 4).

Buttons do not run the graph themselves. Their callbacks put one action in
st.session_state["action"], and app.py performs it at a fixed place on the page, so the live
step tracker always draws in the same spot.
"""

from dataclasses import dataclass
from typing import Any

import streamlit as st

from scout import config

LOCAL_CURRENCY = "Local currency"
SENIORITY_OPTIONS = ["Junior", "Mid", "Senior", "Lead"]
WORK_MODES = ["On-site", "Remote"]
EXAMPLES = ("Data Analyst, Bangalore", "Engineer, Texas")


@dataclass
class RequestChoices:
    """What the request form holds when a run starts."""

    text: str
    seniority: str | None
    work_mode: str | None
    currency: str  # a currency code, or LOCAL_CURRENCY


# --- Request form (hero) ---------------------------------------------------------------------


def request_form(runs_left: int) -> None:
    """The request field, option chips, the build button and the two examples."""
    disabled = runs_left == 0
    with st.form("request_form", border=False, enter_to_submit=True):
        st.text_input(
            "Role and location",
            key="request_text",
            max_chars=config.REQUEST_FIELD_CHARS,
            placeholder="e.g. Data Analyst, Bangalore",
        )
        st.caption(f"Job data covers {country_names()}.")
        st.pills("Seniority (optional)", SENIORITY_OPTIONS, key="seniority")
        left, right = st.columns(2)
        with left:
            st.segmented_control("Work mode (optional)", WORK_MODES, key="work_mode")
        with right:
            st.selectbox("Salary currency", currency_options(), key="currency")
        with st.container(horizontal=True, wrap=True):
            st.form_submit_button(
                "Build brief", type="primary", key="build", disabled=disabled, on_click=queue_start
            )
            for number, example in enumerate(EXAMPLES):
                st.form_submit_button(
                    example,
                    key=f"example_{number}",
                    disabled=disabled,
                    on_click=use_example,
                    args=(example,),
                )


def country_names() -> str:
    """'Austria, Australia, ... and the United States', for the hint under the field."""
    names = [name for name, _ in config.SUPPORTED_COUNTRIES.values()]
    return f"{', '.join(names[:-1])} and {names[-1]}"


def currency_options() -> list[str]:
    """Local currency first, then every currency the FX table can convert to."""
    return [LOCAL_CURRENCY, *config.FX_UNITS_PER_USD]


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
        seniority=state.get("seniority"),
        work_mode=state.get("work_mode"),
        currency=state.get("currency") or LOCAL_CURRENCY,
    )


def compose_request(choices: RequestChoices, saved_currency: str | None) -> str:
    """'Data Analyst, Bangalore. Seniority: senior. Remote roles only. Salaries in USD.'

    The chips are written into the request text, so intake stays the one place that reads a
    request (section 19). "Local currency" is spelled out only when a saved currency would
    otherwise apply, so choosing it really switches back.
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


# --- Clarify card ----------------------------------------------------------------------------


def clarify_card(questions: list[str], form_key: str) -> None:
    """One field per question and a Continue button that resumes the paused run."""
    keys = [f"{form_key}_answer_{number}" for number in range(len(questions))]
    with st.container(border=True, key="clarify_card"):
        st.markdown("**A few questions before searching**")
        st.caption("Short answers are fine. The run continues from where it paused.")
        with st.form(form_key, border=False):
            for question, key in zip(questions, keys, strict=True):
                st.text_input(question, key=key)
            st.form_submit_button(
                "Continue",
                type="primary",
                key=f"{form_key}_continue",
                on_click=queue_answers,
                args=(keys,),
            )


def queue_answers(keys: list[str]) -> None:
    """Continue button: resume with the answers, in question order."""
    answers = [st.session_state.get(key, "").strip() for key in keys]
    st.session_state["action"] = ("resume", answers)


# --- Plan-approval card ----------------------------------------------------------------------


def plan_card(payload: dict[str, Any], form_key: str) -> None:
    """The proposed search plan, editable: approve it as is, or search with the edits."""
    plan = payload["plan"]
    with st.container(border=True, key="plan_card"):
        st.markdown("**Check the search plan**")
        if payload.get("error"):
            st.markdown(f"The last edit could not be used: {payload['error']}")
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
