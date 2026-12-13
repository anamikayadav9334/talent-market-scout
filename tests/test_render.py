"""render: the three brief files, the questions file, saving preferences, and file errors."""

import json
from pathlib import Path
from typing import Any

import pytest
from langgraph.store.memory import InMemoryStore

import scout.nodes.render as render_node
from scout.nodes.load_prefs import PREFS_KEY, prefs_namespace
from scout.nodes.render import render, unservable_brief
from scout.render import brief_markdown, short_number
from scout.schemas import QA, MarketBrief
from scout.state import initial_state
from tests.factories import make_posting, make_request


def finished_state(with_brief: bool = True, **overrides: Any) -> dict[str, Any]:
    """A state at render time; with_brief=False is the unservable path."""
    state: dict[str, Any] = dict(initial_state("Data Analyst, Bangalore", "asha"))
    state.update(request=make_request(), candidates=[make_posting(1)], run_notes=["intake: x"])
    state.update(overrides)
    if with_brief:
        state["brief"] = unservable_brief(state["request"], state)
    return state


def run_config(**configurable: Any) -> dict[str, Any]:
    return {"configurable": {"thread_id": "1234567890abcdef", **configurable}}


async def test_files_go_to_a_folder_named_after_the_request(output_in_tmp: Path) -> None:
    update = await render(finished_state(), run_config(), store=InMemoryStore())

    folder = output_in_tmp / "data-analyst-bangalore-12345678"
    assert sorted(path.name for path in folder.iterdir()) == [
        "brief.json",
        "brief.md",
        "questions.md",
    ]
    MarketBrief.model_validate(json.loads((folder / "brief.json").read_text()))
    markdown = (folder / "brief.md").read_text()
    assert markdown.startswith("# Hiring brief: Data Analyst, Bangalore")
    assert "## Decision trail" in markdown and "1. intake: x" in markdown
    assert "None asked" in (folder / "questions.md").read_text()
    assert update["run_notes"] == [f"render: brief written to {folder}"]


async def test_the_run_config_can_choose_the_folder(tmp_path: Path) -> None:
    folder = tmp_path / "samples" / "clear"
    await render(finished_state(), run_config(output_dir=str(folder)), store=InMemoryStore())
    assert (folder / "brief.md").exists()


async def test_questions_file_lists_every_question_and_answer(tmp_path: Path) -> None:
    answers = [QA(question="Which city?", answer="Austin"), QA(question="Level?", answer="")]
    await render(
        finished_state(clarifications=answers),
        run_config(output_dir=str(tmp_path)),
        store=InMemoryStore(),
    )
    text = (tmp_path / "questions.md").read_text()
    assert "1. **Which city?**\n   Answer: Austin" in text
    assert "2. **Level?**\n   Answer: (no answer)" in text


@pytest.mark.parametrize(
    ("currency", "saved_currency"), [("USD", "USD"), ("INR", None)], ids=["chosen", "default"]
)
async def test_stated_preferences_are_saved(currency: str, saved_currency: str | None) -> None:
    store = InMemoryStore()
    await render(finished_state(request=make_request(currency=currency)), run_config(), store=store)

    item = await store.aget(prefs_namespace("asha"), PREFS_KEY)
    assert item is not None
    assert item.value == {"currency": saved_currency, "country_code": "in"}


async def test_the_unservable_path_builds_a_brief_and_saves_nothing() -> None:
    store = InMemoryStore()
    state = finished_state(
        with_brief=False, request=make_request(country_code="ng", country_supported=False)
    )

    update = await render(state, run_config(), store=store)

    assert "No brief could be made" in update["brief"].summary
    assert await store.aget(prefs_namespace("asha"), PREFS_KEY) is None


async def test_a_file_error_is_reported_and_the_run_still_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def disk_full(*_args: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(render_node, "write_files", disk_full)
    update = await render(finished_state(), run_config(), store=InMemoryStore())

    assert update["run_notes"] == ["render: brief ready, but the files could not be written"]
    assert "No space left on device" in update["errors"][0]


def test_markdown_salary_line_with_and_without_a_band() -> None:
    brief = finished_state()["brief"]
    without = brief_markdown(brief, {}, [])
    assert "**Salary band:** not enough postings state pay to recommend a band\n" in without

    brief.recommendations.salary_band.low, brief.recommendations.salary_band.high = 9e5, 1.5e6
    with_band = brief_markdown(brief, {}, [])
    assert "INR 900,000 to INR 1,500,000 a year (middle half of stated salaries)" in with_band


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (950.4, "950"),
        (9_500, "9.5k"),
        (128_950, "129k"),
        (1_000_000, "1M"),
        (1_100_000, "1.1M"),
        (1_250_000, "1.25M"),
        (12_345_678, "12.35M"),
    ],
)
def test_short_numbers_fit_a_kpi_tile(value: float, expected: str) -> None:
    assert short_number(value) == expected


def test_markdown_lead_skills_say_when_the_evidence_is_thin() -> None:
    brief = finished_state()["brief"]
    assert "- **Lead with:** none stood out\n" in brief_markdown(brief, {}, [])

    brief.recommendations.lead_skills = ["SQL", "Power BI"]
    brief.recommendations.lead_skills_confidence = "Low"
    thin = brief_markdown(brief, {}, [])
    assert "- **Skills to consider:** SQL, Power BI _(low confidence: too few postings" in thin
    assert "Lead with" not in thin

    brief.recommendations.lead_skills_confidence = "Medium"
    assert "- **Lead with:** SQL, Power BI\n" in brief_markdown(brief, {}, [])
