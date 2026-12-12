"""Demand, top titles, confidence rules and evidence ids (sections 6 and 9).

Pure functions, no LLM. Ages are measured from one UTC clock reading (`now`) that aggregate
stores in MarketStats, so every recency figure in a brief uses the same clock.
"""

import re
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from scout.config import (
    COVERAGE_CAP,
    DEMAND_HIGH_MIN_RELEVANT,
    DEMAND_MEDIUM_MIN_RELEVANT,
    EMPLOYERS_HIGH_MIN_RELEVANT,
    EMPLOYERS_MEDIUM_MIN_RELEVANT,
    EVIDENCE_IDS_PER_INSIGHT,
    RECENT_DAYS_LONG,
    RECENT_DAYS_SHORT,
    SALARY_HIGH_MAX_SPREAD,
    SALARY_HIGH_MIN_N,
    SALARY_MEDIUM_MIN_N,
    SKILL_HIGH_MIN_RELEVANT,
    SKILL_HIGH_MIN_SHARE,
    SKILL_MEDIUM_MIN_RELEVANT,
    SKILL_MEDIUM_MIN_SHARE,
    TOP_EMPLOYERS,
    TOP_TITLES,
)
from scout.nodes.clean import COMPANY_SUFFIX, norm
from scout.schemas import (
    Confidence,
    DemandStats,
    MarketStats,
    NameCount,
    Posting,
    SalaryStats,
    SearchCount,
    SkillShare,
)

# metric_key values shared by MarketStats.confidence, evidence_ids and the brief's insights.
DEMAND = "demand"
EMPLOYERS = "employers"
SALARY = "salary"
SECONDS_PER_DAY = 24 * 60 * 60
DAYS_PER_WEEK = 7


def skill_key(name: str) -> str:
    """The metric_key for one skill's insight."""
    return f"skill:{name}"


# --- Demand and titles ---------------------------------------------------------------------


@dataclass(frozen=True)
class Volume:
    """How many relevant ads the whole date range holds, not just the ones downloaded."""

    matching_total: int
    window_days: int
    estimated_relevant: float


def relevant_volume(
    searches: list[SearchCount],
    fetched: list[Posting],
    candidates: list[Posting],
    analysed_ids: set[str],
    relevant: list[Posting],
    default_window: int,
) -> Volume:
    """Scale Adzuna's count of matching ads by each search's own downloaded sample.

    A search stops at the newest max_results ads, so a big market's downloads cover only its
    last few days, while Adzuna's total covers the whole range. Each search's total is scaled
    by the share of its downloads clean kept (unique, on-title) and the share of those
    analysed that were relevant. Scaling per search matters: a broad 'Engineer' search can
    match thousands of ads that are mostly other jobs. When everything was downloaded and
    analysed, the estimate is exactly the relevant count. Broaden only ever widens the date
    range, so the widest window is the last one.
    """
    window = max(max((search.max_days_old for search in searches), default=default_window), 1)
    totals: Counter[str] = Counter()
    for search in searches:
        totals[search.title] += search.total
    fetched_by = Counter(posting.source_query for posting in fetched)
    kept_by = Counter(posting.source_query for posting in candidates)
    analysed_by = Counter(
        posting.source_query for posting in candidates if posting.id in analysed_ids
    )
    relevant_by = Counter(posting.source_query for posting in relevant)
    overall_share = len(relevant) / analysed_by.total() if analysed_by.total() else 0.0

    matching, estimate = 0, 0.0
    for title in totals.keys() | fetched_by.keys():
        title_total = max(totals[title], fetched_by[title])
        matching += title_total
        if not fetched_by[title]:
            continue
        analysed = analysed_by[title]
        share = relevant_by[title] / analysed if analysed else overall_share
        estimate += title_total * kept_by[title] / fetched_by[title] * share
    return Volume(matching_total=matching, window_days=window, estimated_relevant=estimate)


def demand_stats(relevant: list[Posting], now: datetime, volume: Volume) -> DemandStats:
    """Volume, freshness and employers among relevant postings."""
    ages = [age_in_days(posting, now) for posting in relevant]
    employers = employer_counts(relevant)
    return DemandStats(
        relevant=len(relevant),
        share_last_7_days=share(ages, RECENT_DAYS_SHORT),
        share_last_30_days=share(ages, RECENT_DAYS_LONG),
        median_age_days=statistics.median(ages) if ages else None,
        matching_total=volume.matching_total,
        window_days=volume.window_days,
        estimated_relevant=volume.estimated_relevant,
        postings_per_week=volume.estimated_relevant * DAYS_PER_WEEK / volume.window_days,
        distinct_employers=len(employers),
        top_employers=[
            NameCount(name=name, count=count)
            for name, count in employers.most_common(TOP_EMPLOYERS)
        ],
    )


def volume_is_estimated(market: MarketStats) -> bool:
    """True when Adzuna has more matching ads than were downloaded, so volume is estimated
    and the relevant count describes the newest downloads, not the whole date range."""
    return market.demand.matching_total > market.postings_fetched


def age_in_days(posting: Posting, now: datetime) -> float:
    """Days since the posting was created; a clock slightly ahead of ours counts as 0."""
    return max((now - posting.created).total_seconds() / SECONDS_PER_DAY, 0.0)


def share(ages: list[float], days: int) -> float:
    """Share of postings created within the last `days` days."""
    return sum(age <= days for age in ages) / len(ages) if ages else 0.0


def employer_counts(relevant: list[Posting]) -> Counter[str]:
    """Relevant postings per named employer. 'Oracle' and 'Oracle Corporation' count as one
    employer, shown with the spelling most of its postings use."""
    spellings: dict[str, Counter[str]] = {}
    for posting in relevant:
        name = employer_name(posting)
        if name:
            spellings.setdefault(employer_key(name), Counter())[name] += 1
    return Counter({forms.most_common(1)[0][0]: forms.total() for forms in spellings.values()})


def employer_name(posting: Posting) -> str:
    """The company name with tidy spaces; empty when the posting does not name one."""
    return " ".join((posting.company or "").split())


def employer_key(name: str) -> str:
    """The name without case, punctuation or a suffix such as 'Inc' or 'Corporation': the
    same rule clean uses to spot reposts."""
    return COMPANY_SUFFIX.sub("", norm(name))


def top_titles(relevant: list[Posting]) -> list[NameCount]:
    """The most common job titles, after trimming qualifiers such as ' - SQL' or '(Remote)'."""
    spellings: dict[str, Counter[str]] = {}
    for posting in relevant:
        title = core_title(posting.title)
        if title:
            spellings.setdefault(title.lower(), Counter())[title] += 1
    counted = [
        NameCount(name=forms.most_common(1)[0][0], count=sum(forms.values()))
        for forms in spellings.values()
    ]
    counted.sort(key=lambda item: (-item.count, item.name))
    return counted[:TOP_TITLES]


def core_title(title: str) -> str:
    """'Data Analyst - SQL (Remote)' -> 'Data Analyst'."""
    core = re.split(r"\s[-\u2013|/]\s|[(\[,]", title, maxsplit=1)[0]  # \u2013: en dash
    return " ".join(core.split())


# --- Confidence (section 9) ----------------------------------------------------------------


def demand_confidence(relevant: int) -> Confidence:
    """By the number of relevant postings."""
    return by_count(relevant, DEMAND_HIGH_MIN_RELEVANT, DEMAND_MEDIUM_MIN_RELEVANT)


def employers_confidence(relevant: int) -> Confidence:
    """By the number of relevant postings."""
    return by_count(relevant, EMPLOYERS_HIGH_MIN_RELEVANT, EMPLOYERS_MEDIUM_MIN_RELEVANT)


def salary_confidence(salary: SalaryStats) -> Confidence:
    """High needs many salaries that agree; a wide spread is never High."""
    n = salary.n_with_salary
    if n < SALARY_MEDIUM_MIN_N:
        return "Low"
    if n >= SALARY_HIGH_MIN_N and (pay_spread(salary) or 0) <= SALARY_HIGH_MAX_SPREAD:
        return "High"
    return "Medium"


def skill_confidence(skill: SkillShare, relevant: int) -> Confidence:
    """A common skill in a large sample is High; a rarer one or a smaller sample less so."""
    if skill.share >= SKILL_HIGH_MIN_SHARE and relevant >= SKILL_HIGH_MIN_RELEVANT:
        return "High"
    if skill.share >= SKILL_MEDIUM_MIN_SHARE and relevant >= SKILL_MEDIUM_MIN_RELEVANT:
        return "Medium"
    return "Low"


def by_count(count: int, high_min: int, medium_min: int) -> Confidence:
    """High, Medium or Low by two minimum counts."""
    if count >= high_min:
        return "High"
    if count >= medium_min:
        return "Medium"
    return "Low"


def cap_for_coverage(levels: dict[str, Confidence], coverage: float) -> dict[str, Confidence]:
    """If too few postings were analysed, no insight is above Medium."""
    if coverage >= COVERAGE_CAP:
        return levels
    return {key: "Medium" if level == "High" else level for key, level in levels.items()}


def pay_spread(salary: SalaryStats) -> float | None:
    """(P75 - P25) / median: how much pay varies, relative to its middle."""
    if salary.median is None or salary.p25 is None or salary.p75 is None or not salary.median:
        return None
    return (salary.p75 - salary.p25) / salary.median


# --- Evidence ------------------------------------------------------------------------------


def freshest_ids(relevant: list[Posting]) -> list[str]:
    """Example postings for the demand insight: the newest ones."""
    newest = sorted(relevant, key=lambda posting: posting.created, reverse=True)
    return [posting.id for posting in newest[:EVIDENCE_IDS_PER_INSIGHT]]


def employer_example_ids(relevant: list[Posting], employers: list[NameCount]) -> list[str]:
    """One posting from each of the top employers, newest first."""
    newest = sorted(relevant, key=lambda posting: posting.created, reverse=True)
    ids: list[str] = []
    for employer in employers[:EVIDENCE_IDS_PER_INSIGHT]:
        key = employer_key(employer.name)
        match = next(posting for posting in newest if employer_key(employer_name(posting)) == key)
        ids.append(match.id)
    return ids
