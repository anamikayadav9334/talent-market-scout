"""Salary pipeline (section 8): period detection, annualising, outlier removal, percentiles.

Pure functions, no LLM. aggregate calls salary_stats() with the relevant postings only.
Adzuna's predicted salaries are estimates, not what the employer said, so they count as
not disclosed. Every salary left out is counted by reason for the run notes.
"""

import re
import statistics
from dataclasses import dataclass, field

from scout.config import (
    EVIDENCE_IDS_PER_INSIGHT,
    FX_UNITS_PER_USD,
    HOURS_PER_YEAR,
    MONTHS_PER_YEAR,
    SALARY_IQR_MULTIPLIER,
    SALARY_MIN_POSTINGS,
    SALARY_SCALES,
    WORKING_DAYS_PER_YEAR,
    SalaryScale,
)
from scout.schemas import PayPeriod, Posting, SalaryStats

PREDICTED = "estimated by Adzuna, not stated by the employer"
IMPLAUSIBLE = "outside the plausible yearly range"
OUTLIER = "outlier (beyond 1.5 x IQR)"

# Phrases that say how pay is quoted, checked in this order; the first match wins. Bare words
# are avoided on purpose: "monthly reports" or "8 hours a day" say nothing about pay.
PERIOD_WORDS: list[tuple[PayPeriod, str]] = [
    ("hourly", r"per hour|/\s*h(ou)?r\b|\bhourly (rate|pay|wage)"),
    ("daily", r"per day|/\s*day\b|\b(day|daily) rate\b"),
    ("monthly", r"per month|/\s*mo(nth)?\b|\bmonthly (salary|pay)"),
    ("annual", r"per annum|per year|/\s*y(ea)?r\b|\bp\.a\.|\blpa\b|\bctc\b|\bannual (salary|pay)"),
]
PERIOD_PATTERNS = [(period, re.compile(words, re.IGNORECASE)) for period, words in PERIOD_WORDS]
PERIODS_PER_YEAR: dict[PayPeriod, int] = {
    "hourly": HOURS_PER_YEAR,
    "daily": WORKING_DAYS_PER_YEAR,
    "monthly": MONTHS_PER_YEAR,
    "annual": 1,
}


@dataclass
class SalaryResult:
    """SalaryStats plus what the brief needs to explain them."""

    stats: SalaryStats
    excluded: dict[str, int] = field(default_factory=dict)
    evidence_ids: list[str] = field(default_factory=list)


def salary_stats(
    relevant: list[Posting],
    period_hints: dict[str, PayPeriod],
    country_currency: str,
    report_currency: str,
) -> SalaryResult:
    """Annual pay among relevant postings, in report_currency (section 8, steps 1-9)."""
    excluded: dict[str, int] = {}
    values: dict[str, float] = {}
    for posting in relevant:
        point = point_value(posting)
        if point is None:
            continue
        if posting.salary_is_predicted:
            excluded[PREDICTED] = excluded.get(PREDICTED, 0) + 1
            continue
        period = pay_period(posting, period_hints.get(posting.id, "unknown"), country_currency)
        values[posting.id] = point * PERIODS_PER_YEAR[period]
    disclosed = len(values)

    values = drop_implausible(values, country_currency, excluded)
    values = drop_outliers(values, excluded)
    values = {
        posting_id: convert(value, country_currency, report_currency)
        for posting_id, value in values.items()
    }
    stats = summarise(list(values.values()), disclosed, len(relevant), report_currency)
    return SalaryResult(stats, excluded, nearest_to_median(values, stats.median))


def point_value(posting: Posting) -> float | None:
    """The midpoint of min and max, or whichever one is given."""
    given = [value for value in (posting.salary_min, posting.salary_max) if value]
    return sum(given) / len(given) if given else None


def pay_period(posting: Posting, hint: PayPeriod, currency: str) -> PayPeriod:
    """The model's hint, else words in the posting, else the size of the number.

    A stated period is used only if the number is small enough for it. Adzuna already turns
    many hourly ads into yearly figures ("$75-90/hour" arrives as 156,000-187,200), and
    multiplying those by 2,080 again would throw the salary away.
    """
    point = point_value(posting) or 0
    scale = SALARY_SCALES.get(currency)
    text = f"{posting.title} {posting.snippet}"
    words = [period for period, pattern in PERIOD_PATTERNS if pattern.search(text)]
    for period in [hint, *words]:
        if period != "unknown" and (scale is None or fits(period, point, scale)):
            return period
    if scale is None:
        return "annual"
    if point < scale.hourly_max:
        return "hourly"
    if point < scale.monthly_max:
        return "monthly"
    return "annual"


def fits(period: PayPeriod, point: float, scale: SalaryScale) -> bool:
    """True if a number this size can be pay per `period` in this currency."""
    if period == "hourly":
        return point < scale.hourly_max
    if period in ("daily", "monthly"):
        return point < scale.monthly_max
    return True


def drop_implausible(
    values: dict[str, float], currency: str, excluded: dict[str, int]
) -> dict[str, float]:
    """Leave out yearly values no real job pays in this currency."""
    scale = SALARY_SCALES.get(currency)
    if scale is None:
        return values
    kept = {
        key: value for key, value in values.items() if scale.annual_min <= value <= scale.annual_max
    }
    if len(kept) < len(values):
        excluded[IMPLAUSIBLE] = len(values) - len(kept)
    return kept


def drop_outliers(values: dict[str, float], excluded: dict[str, int]) -> dict[str, float]:
    """Tukey fences: leave out values beyond 1.5 x IQR from the quartiles."""
    if len(values) < SALARY_MIN_POSTINGS:
        return values
    p25, _, p75 = quartiles(list(values.values()))
    reach = SALARY_IQR_MULTIPLIER * (p75 - p25)
    kept = {key: value for key, value in values.items() if p25 - reach <= value <= p75 + reach}
    if len(kept) < len(values):
        excluded[OUTLIER] = len(values) - len(kept)
    return kept


def convert(value: float, from_currency: str, to_currency: str) -> float:
    """Static FX conversion through US dollars (an assumption the brief states)."""
    if from_currency == to_currency:
        return value
    return value / FX_UNITS_PER_USD[from_currency] * FX_UNITS_PER_USD[to_currency]


def summarise(values: list[float], disclosed: int, relevant: int, currency: str) -> SalaryStats:
    """Median and quartiles, or none at all when there are too few salaries."""
    sufficient = len(values) >= SALARY_MIN_POSTINGS
    p25, median, p75 = quartiles(values) if sufficient else (None, None, None)
    return SalaryStats(
        currency=currency,
        n_with_salary=len(values),
        disclosure_share=disclosed / relevant if relevant else 0.0,
        median=median,
        p25=p25,
        p75=p75,
        sufficient=sufficient,
    )


def quartiles(values: list[float]) -> tuple[float, float, float]:
    """P25, median and P75, interpolating between values (numpy's default method)."""
    p25, median, p75 = statistics.quantiles(values, n=4, method="inclusive")
    return p25, median, p75


def nearest_to_median(values: dict[str, float], median: float | None) -> list[str]:
    """Example postings for the salary insight: the ones paying closest to the median."""
    if median is None:
        return []
    ordered = sorted(values, key=lambda posting_id: abs(values[posting_id] - median))
    return ordered[:EVIDENCE_IDS_PER_INSIGHT]
