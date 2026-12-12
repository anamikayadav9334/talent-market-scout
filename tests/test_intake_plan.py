"""The Python checks intake and plan apply on top of the model's answer."""

import pytest

from scout import config
from scout.nodes.intake import fallback_intake, intake, settle_request
from scout.nodes.plan import plan, settle_plan, split_exclude_terms, title_variants
from scout.schemas import QA, Ambiguity, IntakeResult, SearchPlan
from scout.state import initial_state
from tests.factories import make_request
from tests.fakes import FakeLLM


def test_unsupported_country_always_gets_a_question() -> None:
    model_said = IntakeResult(request=make_request(country_code="NG", is_clear=True))
    request, questions = settle_request(model_said)
    assert request.country_code == "ng"
    assert request.country_supported is False
    assert request.is_clear is False
    assert len(questions) == 1 and "countries" in questions[0]


def test_unknown_currency_falls_back_to_the_country_currency() -> None:
    request, _ = settle_request(IntakeResult(request=make_request(currency="rupees")))
    assert request.currency == "INR"


def test_questions_decide_clarity_and_are_capped() -> None:
    many = [Ambiguity(topic="role", question=f"Question {n}?") for n in range(5)]
    request, questions = settle_request(IntakeResult(request=make_request(), ambiguities=many))
    assert request.is_clear is False
    assert len(questions) == config.MAX_QUESTIONS


def test_fallback_parser_finds_a_country_named_in_an_answer() -> None:
    answers = [QA(question="Which country is 'Pune' in?", answer="India")]
    result = fallback_intake("Data Analyst, Pune", answers, prefs=None)
    assert result.request.country_code == "in"
    assert result.request.where == "Pune"
    assert result.ambiguities == []


def test_fallback_parser_asks_when_no_country_is_known() -> None:
    result = fallback_intake("Data Analyst, Pune", [], prefs=None)
    assert result.request.country_supported is False
    assert [a.topic for a in result.ambiguities] == ["location"]


async def test_intake_uses_the_fallback_when_models_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLLM().install(monkeypatch)
    fake.fail_everything()
    update = await intake(initial_state("Data Analyst, London, United Kingdom", "demo"))
    assert update["request"].country_code == "gb"
    assert "simple parser" in update["errors"][0]


async def test_intake_cuts_long_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeLLM().install(monkeypatch)
    long_request = "Data Analyst, Bangalore" + " " * (config.MAX_REQUEST_CHARS + 50)
    update = await intake(initial_state(long_request, "demo"))
    assert any("cut to" in note for note in update["run_notes"])


def test_plan_takes_place_and_radius_from_the_request() -> None:
    draft = SearchPlan(title_variants=["Data Analyst", "BI Analyst"], where="Somewhere else")
    plan = settle_plan(draft, make_request(location_scope="region", where="Karnataka"))
    assert plan.where == "Karnataka"
    assert plan.distance_km is None
    assert plan.target_count == config.TARGET_COUNT


def test_title_variants_put_the_normalised_title_first_without_duplicates() -> None:
    titles = title_variants(["data analyst", "BI Analyst", "BI analyst"], make_request())
    assert titles == ["Data Analyst", "BI Analyst"]


def test_title_variants_are_padded_to_two_and_capped_at_four() -> None:
    assert len(title_variants([], make_request())) == config.MIN_TITLE_VARIANTS
    many = [f"Analyst {n}" for n in range(6)]
    assert len(title_variants(many, make_request())) == config.MAX_TITLE_VARIANTS


def test_remote_searches_say_remote() -> None:
    request = make_request(location_scope="remote", where="")
    assert all("remote" in title.lower() for title in title_variants(["BI Analyst"], request))


def test_blank_titles_are_skipped_even_for_remote_searches() -> None:
    request = make_request(location_scope="remote", where="")
    assert title_variants(["  ", "BI Analyst"], request) == [
        "Data Analyst remote",
        "BI Analyst remote",
    ]


def test_seniority_words_are_not_excluded_when_all_levels_are_wanted() -> None:
    """Seen live: 'senior lead manager' cut Bangalore data analyst ads from 64 to 6."""
    terms = ["Senior", "sales", "Sr. Manager", "lead", "data entry"]
    kept, ignored = split_exclude_terms(terms, make_request())
    assert kept == ["sales", "data entry"]
    assert ignored == ["Senior", "Sr. Manager", "lead"]

    draft = SearchPlan(title_variants=["Data Analyst", "BI Analyst"], where="", exclude_terms=terms)
    assert settle_plan(draft, make_request()).exclude_terms == kept


def test_a_requested_level_may_exclude_other_levels() -> None:
    kept, ignored = split_exclude_terms(["intern", "junior"], make_request(seniority="senior"))
    assert (kept, ignored) == (["intern", "junior"], [])


async def test_plan_note_names_the_exclude_words_it_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLM().install(monkeypatch)
    fake.responders[SearchPlan] = lambda _messages: SearchPlan(
        title_variants=["Data Analyst", "BI Analyst"], where="", exclude_terms=["senior", "lead"]
    )
    state = initial_state("Data Analyst, Bangalore", "demo")
    state["request"] = make_request()
    update = await plan(state, {"configurable": {}})

    assert update["plan"].exclude_terms == []
    assert "ignored exclude words senior, lead (all levels wanted)" in update["run_notes"][0]
