"""aggregate: compute every number and label in the brief. No LLM; the single source of truth.

Reads candidates, extractions, raw_postings, search_counts, plan, request. Writes stats and
run_notes.

The relevant set is the candidates the model judged relevant. If it is empty (no candidates,
or every one rejected), the stats are still built, with zeros and Low confidence, and
write_brief explains it. Recency uses one UTC clock reading taken here.
"""

from datetime import UTC, datetime

from scout import stats
from scout.config import MAX_ANALYSE, SUPPORTED_COUNTRIES
from scout.outlook import outlook_label, outlook_signals
from scout.salary import SalaryResult, salary_stats
from scout.schemas import (
    Confidence,
    MarketStats,
    NameCount,
    Posting,
    PostingExtraction,
    SkillShare,
)
from scout.skills import skill_shares
from scout.state import AgentState

SENIOR_LEVELS = ("senior", "lead")


async def aggregate(state: AgentState) -> dict:
    """Merge the batch results into MarketStats."""
    request, search_plan = state["request"], state["plan"]
    assert request is not None and search_plan is not None, "aggregate runs after plan"
    now = datetime.now(UTC)
    candidates = state["candidates"]
    rows = {row.posting_id: row for row in state["extractions"]}
    relevant = [posting for posting in candidates if is_relevant(posting, rows)]
    sent = min(len(candidates), MAX_ANALYSE)
    analysed = sum(posting.id in rows for posting in candidates)
    coverage = analysed / sent if sent else 0.0

    volume = stats.relevant_volume(
        state["search_counts"],
        fetched=len(state["raw_postings"]),
        candidates=len(candidates),
        analysed=analysed,
        relevant=len(relevant),
        default_window=search_plan.max_days_old,
    )
    demand = stats.demand_stats(relevant, now, volume)
    country_currency = SUPPORTED_COUNTRIES.get(request.country_code, ("", request.currency))[1]
    hints = {posting.id: rows[posting.id].pay_period_hint for posting in relevant}
    salary = salary_stats(relevant, hints, country_currency, request.currency)
    skills, skill_evidence = skill_shares(relevant, rows)
    senior = sum(rows[posting.id].seniority in SENIOR_LEVELS for posting in relevant)
    signals = outlook_signals(demand, salary.stats, skills, senior / max(len(relevant), 1))

    market = MarketStats(
        run_started_at=now,
        postings_fetched=len(state["raw_postings"]),
        candidates=len(candidates),
        sent_for_analysis=sent,
        analysed=analysed,
        relevant=len(relevant),
        coverage=coverage,
        demand=demand,
        salary=salary.stats,
        skills=skills,
        top_titles=stats.top_titles(relevant),
        salary_excluded=salary.excluded,
        confidence=confidence_levels(len(relevant), salary, skills, coverage),
        evidence_ids=evidence_ids(relevant, demand.top_employers, salary, skill_evidence),
        outlook_label=outlook_label(signals),
        outlook_signals=signals,
    )
    note = (
        f"aggregate: {market.relevant} relevant of {market.candidates} candidates "
        f"({coverage:.0%} analysed), {salary.stats.n_with_salary} salaries used, "
        f"outlook {market.outlook_label} -> write_brief"
    )
    return {"stats": market, "run_notes": [note]}


def is_relevant(posting: Posting, rows: dict[str, PostingExtraction]) -> bool:
    """True if the model analysed this posting and judged it the requested role."""
    row = rows.get(posting.id)
    return row is not None and row.relevant


def confidence_levels(
    relevant: int, salary: SalaryResult, skills: list[SkillShare], coverage: float
) -> dict[str, Confidence]:
    """Section 9 confidence for every insight, capped when coverage is low."""
    levels: dict[str, Confidence] = {
        stats.DEMAND: stats.demand_confidence(relevant),
        stats.EMPLOYERS: stats.employers_confidence(relevant),
        stats.SALARY: stats.salary_confidence(salary.stats),
    }
    for skill in skills:
        levels[stats.skill_key(skill.name)] = stats.skill_confidence(skill, relevant)
    return stats.cap_for_coverage(levels, coverage)


def evidence_ids(
    relevant: list[Posting],
    employers: list[NameCount],
    salary: SalaryResult,
    skill_evidence: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Example posting ids behind each insight, so every number can be checked."""
    evidence = {
        stats.DEMAND: stats.freshest_ids(relevant),
        stats.EMPLOYERS: stats.employer_example_ids(relevant, employers),
        stats.SALARY: salary.evidence_ids,
    }
    for name, ids in skill_evidence.items():
        evidence[stats.skill_key(name)] = ids
    return evidence
