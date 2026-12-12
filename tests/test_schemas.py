"""Schema rules other code relies on: plan validation and the per-posting skill limit."""

import pytest
from pydantic import ValidationError

from scout import config
from scout.schemas import PostingExtraction, SearchPlan
from scout.state import AgentState, initial_state


def test_search_plan_rejects_too_few_title_variants() -> None:
    with pytest.raises(ValidationError):
        SearchPlan.model_validate({"title_variants": ["Data Analyst"], "where": "Bangalore"})


def test_search_plan_fills_defaults() -> None:
    plan = SearchPlan.model_validate(
        {"title_variants": ["Data Analyst", "BI Analyst"], "where": "Bangalore"}
    )
    assert plan.max_days_old == config.DEFAULT_MAX_DAYS_OLD
    assert plan.target_count == config.TARGET_COUNT


def test_extra_skills_are_trimmed_not_rejected() -> None:
    skills = [f"skill {number}" for number in range(config.MAX_SKILLS_PER_POSTING + 5)]
    extraction = PostingExtraction(
        posting_id="1", relevant=True, seniority="mid", skills=skills, pay_period_hint="annual"
    )
    assert len(extraction.skills) == config.MAX_SKILLS_PER_POSTING


def test_initial_state_sets_every_field() -> None:
    state = initial_state("Data Analyst, Bangalore", "demo")
    assert set(state) == set(AgentState.__annotations__)
