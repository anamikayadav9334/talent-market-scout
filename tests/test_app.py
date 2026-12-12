"""The Streamlit app end to end with AppTest: fake models, fake job search, real graph.

Covers both sample requests, the clarify and plan-approval pauses, the per-session run limit,
the remembered currency (section 25 #7), the evidence filter and the error card.
"""

from collections.abc import Iterator

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scout import adzuna, config, routing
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
    assert app.text_input(key="request_text").value == "Data Analyst, Bangalore"
    assert app.expander[0].label == "New request", "the form folds away once a run starts"
    page = html_text(app)
    assert "Hiring outlook:" in page
    assert "is-done" in page and "Writing" in page
    assert app.metric[0].label == "Relevant postings"
    assert app.get("vega_lite_chart"), "the skills chart is drawn"
    assert len(app.get("download_button")) == 2


def test_ambiguous_request_pauses_for_answers_then_resumes(fake_services: FakeLLM) -> None:
    app = open_app()
    app.button(key="example_1").click().run()

    assert app.session_state["phase"] == "paused"
    assert "waiting for your answers" in html_text(app)
    labels = [field.label for field in app.text_input]
    assert ROLE_QUESTION in labels and PLACE_QUESTION in labels

    thread_id = app.session_state["thread_id"]
    for field in app.text_input:
        if field.label == ROLE_QUESTION:
            field.set_value("software")
        if field.label == PLACE_QUESTION:
            field.set_value("Austin")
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
    assert second.selectbox(key="currency").value == "Local currency"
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
