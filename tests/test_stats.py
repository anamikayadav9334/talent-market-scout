"""Demand, titles, confidence (section 9) and the deterministic outlook (section 10)."""

from dataclasses import dataclass, field
from typing import Any

import pytest

from scout import config, stats
from scout.outlook import outlook_label, outlook_signals
from scout.schemas import DemandStats, NameCount, Posting, SalaryStats, SearchCount, SkillShare
from tests.factories import TEST_NOW, make_posting


def demand(**overrides: Any) -> DemandStats:
    fields: dict[str, Any] = {
        "relevant": 100, "share_last_7_days": 0.5, "share_last_30_days": 1.0,
        "median_age_days": 6.0, "matching_total": 100, "window_days": 30,
        "estimated_relevant": 100.0, "postings_per_week": 5, "distinct_employers": 5,
        "top_employers": [],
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


def searched(total: int, fetched: int, days: int = 30, title: str = "Data Analyst") -> SearchCount:
    return SearchCount(title=title, max_days_old=days, fetched=fetched, total=total)


@dataclass
class Downloads:
    """What the searches downloaded, what clean kept, and what the model analysed and kept."""

    fetched: list[Posting] = field(default_factory=list)
    kept: list[Posting] = field(default_factory=list)
    analysed: set[str] = field(default_factory=set)
    relevant: list[Posting] = field(default_factory=list)

    def add(
        self, title: str, fetched: int, kept: int, relevant: int, analysed: int | None = None
    ) -> "Downloads":
        """One search's downloads: the first `kept` survive clean, the first `relevant` pass."""
        start = len(self.fetched)
        postings = [make_posting(start + n, title=title) for n in range(fetched)]
        self.fetched += postings
        self.kept += postings[:kept]
        self.analysed |= {
            posting.id for posting in postings[: kept if analysed is None else analysed]
        }
        self.relevant += postings[:relevant]
        return self


def volume(searches: list[SearchCount], downloads: Downloads, window: int = 30) -> stats.Volume:
    return stats.relevant_volume(
        searches, downloads.fetched, downloads.kept, downloads.analysed, downloads.relevant,
        default_window=window,
    )  # fmt: skip


def everything_fetched(relevant: int) -> stats.Volume:
    """The volume when Adzuna had no more postings than were downloaded and analysed."""
    return volume([searched(relevant, relevant)], Downloads().add("Data Analyst", *[relevant] * 3))


def test_demand_uses_one_utc_clock_for_every_age() -> None:
    relevant = [make_posting(n, days_old=days) for n, days in enumerate([1, 3, 10, 20])]
    result = stats.demand_stats(relevant, TEST_NOW, everything_fetched(4))

    assert result.share_last_7_days == 0.5
    assert result.share_last_30_days == 1.0
    assert result.median_age_days == pytest.approx(6.5)


def test_when_everything_was_fetched_the_rate_spreads_the_postings_over_the_range() -> None:
    """Not over the days the postings happen to span: 10 postings all from today are not 70
    a week when the search covered 30 days."""
    relevant = [make_posting(n, days_old=0) for n in range(10)]
    result = stats.demand_stats(relevant, TEST_NOW, everything_fetched(10))

    assert (result.matching_total, result.window_days) == (10, 30)
    assert result.estimated_relevant == pytest.approx(10)
    assert result.postings_per_week == pytest.approx(10 * 7 / 30)


def test_a_capped_search_scales_adzunas_total_by_the_sample_shares() -> None:
    """Seen live: Adzuna had 4,048 Texas matches; only the newest 200 were downloaded."""
    downloads = Downloads().add("Data Analyst", fetched=200, kept=180, relevant=75, analysed=150)
    # 90% of the downloaded ads survive cleaning and half of those analysed are relevant.
    assert volume([searched(total=4000, fetched=200)], downloads) == stats.Volume(
        matching_total=4000, window_days=30, estimated_relevant=1800
    )


def test_each_search_is_scaled_by_its_own_relevance() -> None:
    """Seen live: a titles-only 'Engineer' search matched 5,349 Texas ads, mostly other kinds
    of engineer. One pooled share would treat them like the precise search's ads."""
    searches = [
        searched(total=1000, fetched=100, title="Software Engineer"),
        searched(total=5000, fetched=100, title="Engineer"),
    ]
    downloads = Downloads().add("Software Engineer", 100, 100, 90).add("Engineer", 100, 100, 20)
    result = volume(searches, downloads)

    assert result.matching_total == 6000
    assert result.estimated_relevant == pytest.approx(1000 * 0.9 + 5000 * 0.2), "not 3,300"


def test_overlapping_title_searches_are_scaled_down_by_the_duplicates() -> None:
    """Two titles that return the same 100 ads: clean keeps the first search's copies."""
    downloads = Downloads().add("Data Analyst", 100, 100, 100).add("BI Analyst", 100, 0, 0)
    searches = [searched(100, 100), searched(100, 100, title="BI Analyst")]
    result = volume(searches, downloads)
    assert (result.matching_total, result.estimated_relevant) == (200, 100)


def test_a_search_with_nothing_analysed_borrows_the_overall_share() -> None:
    """Its candidates were past the analysis limit, so its own share is unknown."""
    downloads = Downloads().add("Data Analyst", 100, 100, 50)
    downloads.add("BI Analyst", 100, 100, 0, analysed=0)
    searches = [searched(100, 100), searched(100, 100, title="BI Analyst")]
    assert volume(searches, downloads).estimated_relevant == pytest.approx(50 + 50)


def test_the_widest_window_of_a_broadened_search_is_used() -> None:
    downloads = Downloads().add("Data Analyst", fetched=17, kept=12, relevant=12)
    result = volume([searched(5, 5, days=30), searched(12, 12, days=60)], downloads)
    assert result.window_days == 60
    assert result.estimated_relevant == pytest.approx(12)


def test_without_search_counts_the_postings_fetched_and_plan_window_are_used() -> None:
    downloads = Downloads().add("Data Analyst", fetched=60, kept=60, relevant=30)
    assert volume([], downloads, window=14) == stats.Volume(
        matching_total=60, window_days=14, estimated_relevant=30
    )


def test_employers_skip_unnamed_companies_and_count_postings() -> None:
    relevant = [make_posting(n) for n in range(4)]
    relevant[1].company = relevant[0].company
    relevant[2].company = None
    result = stats.demand_stats(relevant, TEST_NOW, everything_fetched(4))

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
    result = stats.demand_stats(relevant, TEST_NOW, everything_fetched(4))

    assert result.distinct_employers == 2
    assert result.top_employers[0] == NameCount(name="Oracle", count=3)
    assert stats.employer_example_ids(relevant, result.top_employers) == [
        "posting-0",
        "posting-3",
    ]


def test_no_relevant_postings_give_zeros_not_errors() -> None:
    result = stats.demand_stats([], TEST_NOW, volume([searched(0, 0)], Downloads()))
    assert (result.relevant, result.postings_per_week, result.median_age_days) == (0, 0, None)
    assert result.estimated_relevant == 0


def test_a_zero_day_search_never_divides_by_zero() -> None:
    downloads = Downloads().add("Data Analyst", 5, 5, 5)
    assert volume([searched(5, 5, days=0)], downloads).window_days == 1


def test_postings_none_could_analyse_give_no_estimate() -> None:
    downloads = Downloads().add("Data Analyst", fetched=200, kept=150, relevant=0, analysed=0)
    assert volume([searched(500, 200)], downloads).estimated_relevant == 0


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
