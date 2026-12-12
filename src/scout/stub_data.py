"""Fake market stats for the stub aggregate node (build step 3).

Only the stub aggregate uses this module, and it is deleted when the real one replaces it.
"""

import statistics
from collections import Counter
from datetime import UTC, datetime

from scout import config
from scout.schemas import (
    DemandStats,
    MarketStats,
    NameCount,
    Posting,
    PostingExtraction,
    SalaryStats,
    SkillShare,
)


def fake_market_stats(
    candidates: list[Posting],
    extractions: list[PostingExtraction],
    postings_fetched: int,
    currency: str,
) -> MarketStats:
    """Simple counts standing in for the real aggregate (sections 8-10)."""
    relevant_ids = {row.posting_id for row in extractions if row.relevant}
    relevant = [posting for posting in candidates if posting.id in relevant_ids]
    skill_counts = Counter(skill for row in extractions if row.relevant for skill in row.skills)
    employers = Counter(posting.company or "Unknown" for posting in relevant)
    salaries = [posting.salary_min for posting in relevant if posting.salary_min is not None]
    sent = min(len(candidates), config.MAX_ANALYSE)
    return MarketStats(
        run_started_at=datetime.now(UTC),
        postings_fetched=postings_fetched,
        candidates=len(candidates),
        sent_for_analysis=sent,
        analysed=len(extractions),
        relevant=len(relevant),
        coverage=len(extractions) / sent if sent else 0.0,
        demand=_fake_demand(relevant, employers),
        salary=_fake_salary(salaries, len(relevant), currency),
        skills=[
            SkillShare(name=name, count=count, share=count / len(relevant))
            for name, count in skill_counts.most_common(config.TOP_SKILLS)
        ],
        top_titles=[NameCount(name=name, count=count) for name, count in _top_titles(relevant)],
        salary_excluded={},
        confidence={"demand": "Medium", "salary": "Medium", "skills": "Medium"},
        evidence_ids={"demand": [p.id for p in relevant[: config.EVIDENCE_IDS_PER_INSIGHT]]},
        outlook_label="Competitive" if relevant else "Favourable",
        outlook_signals={},
    )


def _fake_demand(relevant: list[Posting], employers: Counter[str]) -> DemandStats:
    # Recency shares and age are fixed placeholders until stats.py exists.
    return DemandStats(
        relevant=len(relevant),
        share_last_7_days=0.25 if relevant else 0.0,
        share_last_30_days=1.0 if relevant else 0.0,
        median_age_days=15.0 if relevant else None,
        postings_per_week=len(relevant) / 4,
        distinct_employers=len(employers),
        top_employers=[
            NameCount(name=name, count=count)
            for name, count in employers.most_common(config.TOP_EMPLOYERS)
        ],
    )


def _fake_salary(salaries: list[float], relevant: int, currency: str) -> SalaryStats:
    sufficient = len(salaries) >= config.SALARY_MIN_POSTINGS
    quartiles = statistics.quantiles(salaries, n=4) if sufficient else [None, None, None]
    return SalaryStats(
        currency=currency,
        n_with_salary=len(salaries),
        disclosure_share=len(salaries) / relevant if relevant else 0.0,
        median=quartiles[1],
        p25=quartiles[0],
        p75=quartiles[2],
        sufficient=sufficient,
    )


def _top_titles(relevant: list[Posting]) -> list[tuple[str, int]]:
    return Counter(posting.title for posting in relevant).most_common(config.TOP_TITLES)
