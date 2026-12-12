"""Schema rules other code relies on: plan validation, skill limit, checkpoint registration."""

from types import UnionType
from typing import Annotated, Union, get_args, get_origin, get_type_hints

import pytest
from pydantic import BaseModel, ValidationError

from scout import config
from scout.schemas import PostingExtraction, SearchPlan
from scout.state import CHECKPOINT_TYPES, AgentState, initial_state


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


def pydantic_types_in(annotation: object) -> set[type]:
    """Every Pydantic model inside a type hint such as list[Posting] or Posting | None."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return {annotation}
    if get_origin(annotation) in (Annotated, Union, UnionType, list, dict):
        found: set[type] = set()
        for argument in get_args(annotation):
            found |= pydantic_types_in(argument)
        return found
    return set()


def test_every_state_model_is_registered_with_the_checkpointer() -> None:
    hints = get_type_hints(AgentState, include_extras=True)
    in_state = set().union(*(pydantic_types_in(hint) for hint in hints.values()))
    assert in_state == set(CHECKPOINT_TYPES)
