"""Demand, titles, confidence (section 9) and the deterministic outlook (section 10)."""

from typing import Any

import pytest

from scout import config, stats
from scout.outlook import outlook_label, outlook_signals
from scout.schemas import DemandStats, NameCount, SalaryStats, SkillShare
from tests.factories import TEST_NOW, make_posting


def demand(**overrides: Any) -> DemandStats:
    fields: dict[str, Any] = {
        "relevant": 100, "share_last_7_days": 0.5, "share_last_30_days": 1.0,
        "median_age_days": 6.0, "days_covered": 20.0, "postings_per_week": 5,
        "distinct_employers": 5, "top_employers": [],
    }  # fmt: skip
    fields.update(overrides)
    return DemandStats(**fields)


def salary(n: int = 40, median: float | None = 100.0, p25: float = 90.0, p75: float = 110.0):
    sufficient = median is not None
    return SalaryStats(
        currency="USD", n_with_salary=n, disclosure_share=0.5, median=median,
        p25=p25 if sufficient else None, p75=p75 if sufficient else None, sufficient=sufficient,
    )  # fmt: skip


def skill(share: float, name: str = "SQL") -> SkillShare:
    return SkillShare(name=name, count=int(share * 100), share=share)


# --- Demand and titles ---------------------------------------------------------------------


def test_demand_uses_one_utc_clock_for_every_age() -> None:
    relevant = [make_posting(n, days_old=days) for n, days in enumerate([1, 3, 10, 20])]
    result = stats.demand_stats(relevant, TEST_NOW)

    assert result.share_last_7_days == 0.5
    assert result.share_last_30_days == 1.0
    assert result.median_age_days == pytest.approx(6.5)
    assert result.days_covered == pytest.approx(20)
    assert result.postings_per_week == pytest.approx(4 * 7 / result.days_covered)


def test_postings_per_week_never_divides_by_less_than_a_day() -> None:
    relevant = [make_posting(n, days_old=0) for n in range(10)]
    result = stats.demand_stats(relevant, TEST_NOW)
    assert (result.days_covered, result.postings_per_week) == (1, 70)


def test_employers_skip_unnamed_companies_and_count_postings() -> None:
    relevant = [make_posting(n) for n in range(4)]
    relevant[1].company = relevant[0].company
    relevant[2].company = None
    result = stats.demand_stats(relevant, TEST_NOW)

    assert result.distinct_employers == 2
    assert result.top_employers[0] == NameCount(name="Company 0", count=2)
    assert stats.employer_example_ids(relevant, result.top_employers) == [
        "posting-0",
        "posting-3",
    ]


def test_one_employer_with_and_without_a_company_suffix_counts_once() -> None:
    """Seen live: 'Oracle' (14) and 'Oracle Corporation' (4) were listed as two employers."""
    relevant = [make_posting(n) for n in range(4)]
    for posting, company in zip(
        relevant, ["Oracle", "Oracle", "Oracle Corporation", "Maximus"], strict=True
    ):
        posting.company = company
    result = stats.demand_stats(relevant, TEST_NOW)

    assert result.distinct_employers == 2
    assert result.top_employers[0] == NameCount(name="Oracle", count=3)
    assert stats.employer_example_ids(relevant, result.top_employers) == [
        "posting-0",
        "posting-3",
    ]


def test_no_relevant_postings_give_zeros_not_errors() -> None:
    result = stats.demand_stats([], TEST_NOW)
    assert (result.relevant, result.postings_per_week, result.median_age_days) == (0, 0, None)
    assert result.days_covered == 0


def test_top_titles_group_qualified_titles() -> None:
    titles = ["Data Analyst - SQL", "data analyst (Remote)", "Data Analyst", "BI Analyst"]
    relevant = [make_posting(n, title=title) for n, title in enumerate(titles)]
    assert stats.top_titles(relevant) == [
        NameCount(name="Data Analyst", count=3),
        NameCount(name="BI Analyst", count=1),
    ]


# --- Confidence ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("relevant", "level"), [(50, "High"), (49, "Medium"), (15, "Medium"), (14, "Low")]
)
def test_demand_and_employer_confidence(relevant: int, level: str) -> None:
    assert stats.demand_confidence(relevant) == level
    assert stats.employers_confidence(relevant) == level


def test_salary_confidence_needs_many_salaries_that_agree() -> None:
    assert stats.salary_confidence(salary(n=30)) == "High"
    assert stats.salary_confidence(salary(n=30, p25=50, p75=120)) == "Medium", "wide spread"
    assert stats.salary_confidence(salary(n=10)) == "Medium"
    assert stats.salary_confidence(salary(n=9)) == "Low"
    assert stats.salary_confidence(salary(n=3, median=None)) == "Low"


def test_skill_confidence_depends_on_share_and_sample_size() -> None:
    assert stats.skill_confidence(skill(0.25), relevant=50) == "High"
    assert stats.skill_confidence(skill(0.25), relevant=49) == "Medium"
    assert stats.skill_confidence(skill(0.15), relevant=15) == "Medium"
    assert stats.skill_confidence(skill(0.14), relevant=200) == "Low"


def test_low_coverage_caps_every_insight_at_medium() -> None:
    levels = {"demand": "High", "salary": "Low"}
    assert stats.cap_for_coverage(levels, 0.79) == {"demand": "Medium", "salary": "Low"}
    assert stats.cap_for_coverage(levels, config.COVERAGE_CAP) == levels


# --- Outlook -------------------------------------------------------------------------------


def test_high_pressure_and_a_senior_market_is_hard_to_fill() -> None:
    signals = outlook_signals(
        demand(postings_per_week=40), salary(p25=60, p75=130), [skill(0.6)], senior_share=0.6
    )
    assert signals == {
        "volume": 2, "employers": 0, "seniority": 2, "specialisation": 0, "pay_spread": 2,
    }  # fmt: skip
    assert outlook_label(signals) == "Hard to fill"


def test_rare_top_skill_counts_as_specialised() -> None:
    signals = outlook_signals(
        demand(postings_per_week=40), salary(p25=70, p75=110), [skill(0.2)], senior_share=0.1
    )
    assert (signals["specialisation"], signals["pay_spread"]) == (2, 1)
    assert outlook_label(signals) == "Hard to fill"


def test_high_volume_and_many_employers_is_competitive() -> None:
    signals = outlook_signals(
        demand(postings_per_week=40, distinct_employers=40), salary(), [skill(0.6)], 0.1
    )
    assert outlook_label(signals) == "Competitive"


def test_quiet_market_is_favourable() -> None:
    signals = outlook_signals(demand(), salary(), [skill(0.6)], senior_share=0.1)
    assert outlook_label(signals) == "Favourable"


def test_no_data_scores_zero_everywhere_and_is_favourable() -> None:
    empty = demand(relevant=0, postings_per_week=0, distinct_employers=0)
    signals = outlook_signals(empty, salary(n=0, median=None), [], senior_share=0.0)
    assert set(signals.values()) == {0}
    assert outlook_label(signals) == "Favourable"
