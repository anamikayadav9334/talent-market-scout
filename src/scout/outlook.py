"""Deterministic hiring-outlook score (section 10). No LLM: the model only explains the label.

Five signals from MarketStats, each scored 0, 1 or 2 against the cut-offs in config.py:
volume (postings per week), employers (distinct), seniority (senior or lead share),
specialisation (how rare even the top skill is) and pay_spread ((P75 - P25) / median).

  Hard to fill: volume + pay_spread >= 3, and seniority or specialisation scores 2
  Competitive:  volume and employers both score 2
  Favourable:   otherwise (including no data, where the brief says there is no evidence)

Postings show demand, not the supply of candidates; the README states that limitation.
"""

from scout.config import (
    OUTLOOK_EMPLOYERS,
    OUTLOOK_HIGH_PRESSURE,
    OUTLOOK_PAY_SPREAD,
    OUTLOOK_SENIOR_SHARE,
    OUTLOOK_TOP_SKILL_SHARE,
    OUTLOOK_VOLUME_PER_WEEK,
)
from scout.schemas import DemandStats, OutlookLabel, SalaryStats, SkillShare
from scout.stats import pay_spread

TOP_SCORE = 2


def outlook_signals(
    demand: DemandStats, salary: SalaryStats, skills: list[SkillShare], senior_share: float
) -> dict[str, int]:
    """Score each signal from 0 to 2. Missing data scores 0."""
    spread = pay_spread(salary) if salary.sufficient else None
    return {
        "volume": score(demand.postings_per_week, OUTLOOK_VOLUME_PER_WEEK),
        "employers": score(demand.distinct_employers, OUTLOOK_EMPLOYERS),
        "seniority": score(senior_share, OUTLOOK_SENIOR_SHARE) if demand.relevant else 0,
        "specialisation": rarity(skills[0].share) if skills else 0,
        "pay_spread": score(spread, OUTLOOK_PAY_SPREAD) if spread is not None else 0,
    }


def outlook_label(signals: dict[str, int]) -> OutlookLabel:
    """Turn the signal scores into one label, using the rules in the module docstring."""
    pressure = signals["volume"] + signals["pay_spread"]
    hard_to_find = TOP_SCORE in (signals["seniority"], signals["specialisation"])
    if pressure >= OUTLOOK_HIGH_PRESSURE and hard_to_find:
        return "Hard to fill"
    if signals["volume"] == TOP_SCORE and signals["employers"] == TOP_SCORE:
        return "Competitive"
    return "Favourable"


def score(value: float, cutoffs: tuple[float, float]) -> int:
    """0 below the first cut-off, 1 from the first, 2 from the second."""
    low, high = cutoffs
    if value >= high:
        return 2
    if value >= low:
        return 1
    return 0


def rarity(top_skill_share: float) -> int:
    """Scored the other way round: the rarer even the top skill is, the more specialised."""
    some, very = OUTLOOK_TOP_SKILL_SHARE
    if top_skill_share < very:
        return 2
    if top_skill_share < some:
        return 1
    return 0
