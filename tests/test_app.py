"""The Streamlit app end to end with AppTest: fake models, fake job search, real graph.

Covers both sample requests, the clarify and plan-approval pauses, the per-session run limit,
the remembered currency (section 25 #7), the evidence filter and the error card.
"""

from collections.abc import Iterator

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scout import adzuna, config, routing, state
from tests.factories import fake_fetch
from tests.fakes import PLACE_QUESTION, ROLE_QUESTION, FakeLLM

APP_TIMEOUT_S = 60  # a whole run with fake models takes a second or two; leave slack for CI


@pytest.fixture(autouse=True)
def fresh_graph() -> Iterator[None]:
    """Each test starts with a newly compiled graph, so saved preferences never leak."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


@pytest.fixture
def fake_services(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    """Fake models and a job search that returns 40 postings per title."""
    monkeypatch.setattr(adzuna, "fetch_postings", fake_fetch(40))
    return FakeLLM().install(monkeypatch)


def open_app() -> AppTest:
    app = AppTest.from_file("../app.py", default_timeout=APP_TIMEOUT_S).run()
    assert not app.exception
    return app


def start(app: AppTest, text: str) -> AppTest:
    app.text_input(key="request_text").set_value(text)
    app.button(key="build").click().run()
    assert not app.exception
    return app


def html_text(app: AppTest) -> str:
    return " ".join(str(element.value) for element in app.markdown)


def test_clear_request_shows_the_brief(fake_services: FakeLLM) -> None:
    app = open_app()
    app.button(key="example_0").click().run()

    assert not app.exception
    assert app.session_state["phase"] == "done"
    assert app.session_state["request_label"] == "Software Engineer, Bangalore"
    assert not app.text_input, "the request card gives way to the brief"
    page = html_text(app)
    assert "Hiring outlook" in page and "Software Engineer" in page
    assert [panel.label for panel in app.expander][:2] == ["Run notes", "Decision trail"]
    assert [tile.label for tile in app.metric] == [
        "Relevant postings",
        "Median salary (INR a year)",
        "Middle 50% (INR a year)",
        "Pay disclosed",
    ]
    assert app.get("vega_lite_chart"), "the skills chart is drawn"
    assert len(app.get("download_button")) == 2


def test_new_brief_returns_to_the_request_card_with_its_choices(fake_services: FakeLLM) -> None:
    app = open_app()
    app.text_input(key="user_name").set_value("Luck").run()
    app.selectbox(key="work_mode").set_value("Remote").run()
    app.button(key="example_0").click().run()
    assert app.session_state["phase"] == "done"

    app.button(key="new_brief").click().run()

    assert not app.exception
    assert app.session_state["phase"] == "input"
    assert "Know the market before you hire." in html_text(app)
    assert app.text_input(key="request_text").value == "Software Engineer, Bangalore"
    assert app.text_input(key="user_name").value == "Luck", "kept while the brief was shown"
    assert app.selectbox(key="work_mode").value == "Remote"
    assert app.selectbox(key="seniority").value == "Any", "an unset level still reads Any"
    # The browser dropped these fields with the brief: they must be sent back, not just kept.
    assert app.text_input(key="request_text").proto.set_value
    assert app.text_input(key="user_name").proto.set_value
    assert app.selectbox(key="work_mode").proto.set_value


def test_request_screen_reruns_leave_unsent_typing_alone(fake_services: FakeLLM) -> None:
    """Changing a dropdown reruns the app while the request is typed but not sent. The rerun must
    not push the stored value into the form fields, or the browser wipes the typing."""
    app = open_app()
    app.selectbox(key="seniority").set_value("Senior").run()

    assert not app.exception
    for key in ("request_text", "user_name"):
        assert not app.text_input(key=key).proto.set_value, key
    for key in ("seniority", "work_mode", "currency"):
        assert not app.selectbox(key=key).proto.set_value, key


def test_capped_search_labels_the_postings_tile_as_analysed(
    fake_services: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adzuna, "fetch_postings", fake_fetch(40, total=400))
    app = start(open_app(), "Data Analyst, Bangalore")

    assert app.session_state["phase"] == "done"
    tile = app.metric[0]
    assert tile.label == "Relevant postings analysed", "the count is a sample, not the market"
    assert "newest" in tile.help


def test_ambiguous_request_pauses_for_answers_then_resumes(fake_services: FakeLLM) -> None:
    app = open_app()
    app.button(key="example_1").click().run()

    assert app.session_state["phase"] == "paused"
    page = html_text(app)
    assert "Paused · waiting for you" in page and "Round 1 of 2" in page
    labels = [field.label for field in app.text_input]
    assert labels == [f"1. {ROLE_QUESTION}", f"2. {PLACE_QUESTION}"]

    thread_id = app.session_state["thread_id"]
    app.text_input[0].set_value("software")
    app.text_input[1].set_value("Austin")
    next(button for button in app.button if button.label == "Continue").click().run()

    assert not app.exception
    assert app.session_state["phase"] == "done"
    assert app.session_state["thread_id"] == thread_id, "resume continues the same thread"
    result = app.session_state["result"]
    assert [qa.answer for qa in result.brief.run_notes.questions_and_answers] == [
        "software",
        "Austin",
    ]
    assert app.session_state["runs_used"] == 1, "answering a pause is not a new run"


def test_empty_request_asks_for_one_and_spends_no_run(fake_services: FakeLLM) -> None:
    app = start(open_app(), "   ")

    assert app.session_state["phase"] == "input"
    assert app.session_state["runs_used"] == 0
    assert any("Type a role and a place first" in str(block.value) for block in app.markdown)


def test_unsupported_country_ends_with_a_brief_without_numbers(fake_services: FakeLLM) -> None:
    app = start(open_app(), "Data Analyst, Lagos")
    for round_number in (1, 2):
        assert app.session_state["phase"] == "paused"
        assert f"Round {round_number} of 2" in html_text(app)
        next(button for button in app.button if button.label == "Continue").click().run()
        assert not app.exception

    assert app.session_state["phase"] == "done"
    assert not app.metric, "no postings were searched, so there are no key numbers"
    page = html_text(app)
    assert "no postings for Lagos" in page
    assert "Recommendations" not in page, "nothing was searched, so there is nothing to advise"
    assert app.button(key="new_brief")


def test_plan_card_approves_and_edits(
    fake_services: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "REQUIRE_PLAN_APPROVAL", True)
    app = start(open_app(), "Data Analyst, Bangalore")
    assert app.session_state["phase"] == "paused"
    assert "waiting for your approval" in html_text(app)

    titles = next(area for area in app.text_area if area.label.startswith("Job titles"))
    titles.set_value("Data Analyst\nBusiness Analyst")
    next(button for button in app.button if button.label == "Search with my edits").click().run()

    assert not app.exception
    assert app.session_state["phase"] == "done"
    assert any("approve_plan: plan edited" in note for note in app.session_state["result"].trail)


def test_examples_use_the_dropdown_choices(
    fake_services: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []
    real_initial_state = state.initial_state

    def spy(raw_request: str, user_id: str) -> state.AgentState:
        requests.append(raw_request)
        return real_initial_state(raw_request, user_id)

    monkeypatch.setattr(state, "initial_state", spy)
    app = open_app()
    seniority = app.selectbox(key="seniority")
    assert seniority.value == "Any", "no level until one is picked"

    seniority.set_value("Senior").run()
    app.button(key="example_0").click().run()

    assert not app.exception
    assert requests == ["Software Engineer, Bangalore. Seniority: senior."]


def test_run_limit_disables_new_runs(fake_services: FakeLLM) -> None:
    app = open_app()
    app.session_state["runs_used"] = config.RUNS_PER_SESSION
    app.run()

    assert app.button(key="build").disabled
    assert any("has used its" in caption.value for caption in app.caption)


def test_currency_is_remembered_for_the_same_name(fake_services: FakeLLM) -> None:
    first = open_app()
    first.text_input(key="user_name").set_value("Luck").run()
    first.selectbox(key="currency").set_value("USD")
    start(first, "Data Analyst, Bangalore")
    assert first.session_state["result"].brief.recommendations.salary_band.currency == "USD"

    second = open_app()  # a new browser session on the same server
    assert second.selectbox(key="currency").value == "Local"
    second.text_input(key="user_name").set_value("luck").run()
    assert second.selectbox(key="currency").value == "USD"


def test_evidence_filter_shows_one_insights_postings(fake_services: FakeLLM) -> None:
    app = start(open_app(), "Data Analyst, Bangalore")
    insight = app.session_state["result"].brief.insights[0]

    app.selectbox(key="evidence_filter").set_value(0).run()

    table = app.dataframe[0].value
    assert len(table) == len(insight.evidence_ids)


def test_unexpected_error_shows_the_error_card(
    fake_services: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_brief(*_args: object) -> str:
        raise RuntimeError("disk full")

    monkeypatch.setattr("ui.brief_view.brief_markdown", broken_brief)
    monkeypatch.setattr("scout.nodes.render.brief_markdown", broken_brief)
    app = start(open_app(), "Data Analyst, Bangalore")

    assert app.session_state["phase"] == "error"
    assert "disk full" in app.session_state["error"]
    assert "The run stopped" in html_text(app)
