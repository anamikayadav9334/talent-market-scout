"""write_brief: the model words the brief, Python owns every number, label, skill and title."""

from typing import Any

import pytest
from langchain_core.messages import BaseMessage

import scout.nodes.aggregate as aggregate_node
from scout.nodes.aggregate import aggregate
from scout.nodes.write_brief import write_brief
from scout.schemas import (
    BriefProse,
    InsightSentence,
    PostingExtraction,
    SearchCount,
    SearchPlan,
)
from scout.state import initial_state
from tests.factories import FrozenClock, make_posting, make_request
from tests.fakes import FakeLLM, fake_brief


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    return FakeLLM().install(monkeypatch)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """aggregate measures ages from TEST_NOW, the time the test postings are dated against."""
    monkeypatch.setattr(aggregate_node, "datetime", FrozenClock)


async def state_after_aggregate(
    relevant: int = 60, max_age: int = 20, **overrides: Any
) -> dict[str, Any]:
    """A state as write_brief sees it, with real MarketStats from aggregate."""
    postings = [make_posting(number, days_old=number % max_age) for number in range(relevant)]
    for posting in postings:
        posting.salary_min = posting.salary_max = 1_000_000 + posting_number(posting) * 10_000
    rows = [
        PostingExtraction(
            posting_id=posting.id, relevant=True, seniority="mid", skills=["SQL", "Python"]
        )
        for posting in postings
    ]
    state: dict[str, Any] = dict(initial_state("Data Analyst, Bangalore", "demo"))
    state.update(
        request=make_request(),
        plan=SearchPlan(
            title_variants=["Data Analyst", "BI Analyst"],
            where="Bangalore",
            broader_titles=["Analyst"],
        ),
        candidates=postings,
        raw_postings=postings,
        extractions=rows,
        dropped={"duplicate id": 4},
    )
    state.update(overrides)
    state.update(await aggregate(state))
    return state


def posting_number(posting: Any) -> int:
    return int(posting.id.split("-")[1])


def prose(**overrides: Any):
    """A responder that returns fixed BriefProse fields on top of the drafts' own wording."""

    def respond(messages: list[BaseMessage]) -> BriefProse:
        answer = fake_brief(messages)
        return answer.model_copy(update=overrides)

    return respond


async def test_numbers_labels_and_band_come_from_the_stats(fake_llm: FakeLLM) -> None:
    state = await state_after_aggregate()
    brief = (await write_brief(state))["brief"]
    stats = state["stats"]

    assert brief.outlook.label == stats.outlook_label
    assert (brief.recommendations.salary_band.low, brief.recommendations.salary_band.high) == (
        stats.salary.p25,
        stats.salary.p75,
    )
    demand = next(insight for insight in brief.insights if insight.metric_key == "demand")
    assert demand.confidence == stats.confidence["demand"]
    assert demand.n_postings == 60
    assert demand.evidence_ids == stats.evidence_ids["demand"]
    assert "60 relevant postings" in demand.text
    assert brief.recommendations.lead_skills == ["Python", "SQL"]


async def test_a_sentence_with_a_new_number_is_replaced_by_the_draft(fake_llm: FakeLLM) -> None:
    def invents(messages: list[BaseMessage]) -> BriefProse:
        answer = fake_brief(messages)
        answer.insight_sentences[0] = InsightSentence(
            metric_key="demand", text="Around 75 postings a week, a booming market."
        )
        answer.insight_sentences[1].text = "Lots of companies are hiring right now."
        answer.summary = "Pay is about INR 2 million, so act fast."
        return answer

    fake_llm.responders[BriefProse] = invents
    update = await write_brief(await state_after_aggregate())
    brief = update["brief"]

    assert brief.insights[0].text.startswith("60 relevant postings")
    assert brief.insights[1].text == "Lots of companies are hiring right now."
    assert brief.summary.startswith("60 relevant Data Analyst postings")
    assert "2 piece(s) failed the checks" in update["run_notes"][0]


async def test_skills_and_titles_outside_the_stats_are_dropped(fake_llm: FakeLLM) -> None:
    fake_llm.responders[BriefProse] = prose(
        lead_skills=["Rust", "sql", "SQL"], job_title="Chief Data Wizard"
    )
    brief = (await write_brief(await state_after_aggregate()))["brief"]

    assert brief.recommendations.lead_skills == ["SQL"]
    assert brief.recommendations.job_title == "Data Analyst"


async def test_both_models_down_still_ship_the_template_brief(fake_llm: FakeLLM) -> None:
    fake_llm.fail_everything()
    update = await write_brief(await state_after_aggregate())

    assert update["brief"].summary.startswith("60 relevant Data Analyst postings")
    assert "used template prose" in update["errors"][0]
    assert update["brief"].run_notes.errors == update["errors"]
    assert "template prose used" in update["run_notes"][0]


async def test_no_relevant_postings_explain_why_without_a_model_call(fake_llm: FakeLLM) -> None:
    update = await write_brief(await state_after_aggregate(relevant=0))
    brief = update["brief"]

    assert fake_llm.calls == []
    assert brief.summary.startswith("No relevant Data Analyst postings were found")
    assert "Try Analyst" in brief.summary
    assert brief.outlook.label == "Favourable"
    assert brief.outlook.reason == "No postings, so no evidence either way."
    assert brief.recommendations.salary_band.low is None


async def test_run_notes_list_assumptions_and_everything_left_out(fake_llm: FakeLLM) -> None:
    state = await state_after_aggregate(
        request=make_request(currency="USD", is_clear=False), retry_count=1
    )
    notes = (await write_brief(state))["brief"].run_notes

    assert notes.dropped["duplicate id"] == 4
    assert notes.retries_used == 1
    assumptions = " ".join(notes.assumptions)
    assert "1 USD = 88.00 INR" in assumptions
    assert "widened 1 time(s)" in assumptions
    assert "still unclear" in assumptions
    assert "Search area: Bangalore (within 25 km)" in assumptions


async def test_employer_sentence_reads_well_when_each_has_one_posting(fake_llm: FakeLLM) -> None:
    brief = (await write_brief(await state_after_aggregate(relevant=20)))["brief"]
    employers = next(insight for insight in brief.insights if insight.metric_key == "employers")
    assert employers.text == "20 employers are hiring, each with a single posting."


async def test_postings_that_could_not_be_analysed_are_not_called_irrelevant(
    fake_llm: FakeLLM,
) -> None:
    state = await state_after_aggregate(extractions=[], failed_batches=[0, 1])
    brief = (await write_brief(state))["brief"]

    assert brief.summary.startswith("60 Data Analyst postings were found in Bangalore")
    assert "none could be analysed" in brief.summary
    assert "No relevant" not in brief.insights[0].text
    assert "0 of 60 postings were analysed." in brief.run_notes.assumptions


async def test_a_summary_that_names_no_lead_skill_is_replaced(fake_llm: FakeLLM) -> None:
    fake_llm.responders[BriefProse] = prose(
        summary="Plenty of hiring going on. Review the details below.", lead_skills=["SQL"]
    )
    brief = (await write_brief(await state_after_aggregate()))["brief"]

    assert brief.summary.endswith("Lead the job ad with Python, SQL.")
    assert brief.recommendations.lead_skills == ["Python", "SQL"], "the template's own skills"


async def test_the_weekly_rate_spreads_the_postings_over_the_days_searched(
    fake_llm: FakeLLM,
) -> None:
    """Every matching ad was downloaded, so the count is exact and needs no estimate."""
    fake_llm.fail_everything()  # so the brief shows the template's own wording
    brief = (await write_brief(await state_after_aggregate(max_age=4)))["brief"]

    assert brief.insights[0].text.startswith(
        "60 relevant postings over the last 30 days, about 14 a week; "
    )
    assert "over the last 30 days, about 14 a week." in brief.summary
    assert not any("Adzuna lists" in note for note in brief.run_notes.assumptions)


async def test_a_capped_search_estimates_the_volume_from_adzunas_total(
    fake_llm: FakeLLM,
) -> None:
    """Adzuna counts 600 matches per title. Of the 60 'Data Analyst' downloads, all are unique
    and relevant; the 60 'BI Analyst' downloads were all duplicates, so 600 are relevant."""
    fake_llm.fail_everything()
    counts = [
        SearchCount(title=title, max_days_old=30, fetched=60, total=600)
        for title in ("Data Analyst", "BI Analyst")
    ]
    downloaded = [make_posting(number) for number in range(60)]
    downloaded += [make_posting(number, title="BI Analyst") for number in range(60, 120)]
    state = await state_after_aggregate(search_counts=counts, raw_postings=downloaded)
    brief = (await write_brief(state))["brief"]

    assert brief.insights[0].text == (
        "Adzuna lists 1,200 matching ads from the last 30 days, an estimated 600 of them "
        "relevant (about 140 a week); the other figures come from the newest 60."
    ), "no 7-day share: the newest postings are recent by construction"
    assert brief.summary.startswith(
        "An estimated 600 relevant Data Analyst postings appeared in Bangalore (within 25 km) "
        "over the last 30 days, about 140 a week; the figures below come from the newest 60."
    )
    note = next(note for note in brief.run_notes.assumptions if "Adzuna lists" in note)
    assert note.startswith(
        "Adzuna lists 1,200 matching ads for these searches over the last 30 days (an ad found "
        "by two searches counts twice), but only the newest 120 were downloaded."
    )
    assert "come from the downloaded postings only" in note


def skill_rows(state: dict[str, Any], skills_by_posting: dict[int, list[str]]) -> list:
    """Extractions where only the listed postings mention skills."""
    return [
        PostingExtraction(
            posting_id=posting.id,
            relevant=True,
            seniority="mid",
            skills=skills_by_posting.get(number, []),
        )
        for number, posting in enumerate(state["candidates"])
    ]


async def thin_state(relevant: int = 60, mentions: int = 5) -> dict[str, Any]:
    """SQL in the first few postings, Python in fewer, no other skills."""
    base = await state_after_aggregate(relevant=relevant)
    skills = {n: ["SQL", "Python"] if n < 3 else ["SQL"] for n in range(mentions)}
    return await state_after_aggregate(relevant=relevant, extractions=skill_rows(base, skills))


async def test_skills_few_postings_mention_are_a_starting_point_not_a_lead(
    fake_llm: FakeLLM,
) -> None:
    """Seen live: 'Lead with SQL, Power BI, Azure' when Azure was in 1 posting of 44."""
    fake_llm.fail_everything()  # the template's own wording
    brief = (await write_brief(await thin_state()))["brief"]

    assert "Lead the job ad" not in brief.summary
    assert brief.summary.endswith(
        "No skill appears in 15% or more of the postings, so treat the most mentioned skills "
        "(SQL, Python) as a starting point, not a requirement."
    )
    assert brief.recommendations.lead_skills == ["SQL", "Python"]
    assert brief.recommendations.lead_skills_confidence == "Low"


async def test_a_small_sample_says_why_its_skills_are_only_a_start(fake_llm: FakeLLM) -> None:
    fake_llm.fail_everything()
    brief = (await write_brief(await state_after_aggregate(relevant=10)))["brief"]

    assert brief.summary.endswith(
        "With only 10 relevant postings, treat the most mentioned skills (Python, SQL) as a "
        "starting point, not a requirement."
    )
    assert brief.recommendations.lead_skills_confidence == "Low"


async def test_only_skills_the_postings_back_are_recommended_to_lead_with(
    fake_llm: FakeLLM,
) -> None:
    base = await state_after_aggregate()
    skills = {n: ["SQL", "Python"] if n < 3 else ["SQL"] for n in range(60)}
    state = await state_after_aggregate(extractions=skill_rows(base, skills))
    brief = (await write_brief(state))["brief"]

    assert brief.recommendations.lead_skills == ["SQL"], "Python is in 3 of 60, so Low"
    assert brief.recommendations.lead_skills_confidence == "High"


async def test_a_summary_that_says_lead_with_thin_skills_is_replaced(fake_llm: FakeLLM) -> None:
    fake_llm.responders[BriefProse] = prose(
        summary="Plenty of hiring. Lead the job ad with SQL.", lead_skills=["SQL"]
    )
    update = await write_brief(await thin_state())
    brief = update["brief"]

    assert "as a starting point, not a requirement." in brief.summary
    assert "Lead the job ad" not in brief.summary
    assert "1 piece(s) failed the checks" in update["run_notes"][0]
