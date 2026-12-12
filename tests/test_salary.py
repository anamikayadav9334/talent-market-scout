"""Salary pipeline (section 8): hourly, monthly, predicted, missing, outliers, FX, too few."""

import pytest

from scout.salary import IMPLAUSIBLE, OUTLIER, PREDICTED, pay_period, salary_stats
from scout.schemas import PayPeriod, Posting
from tests.factories import make_posting


def paid(
    number: int,
    low: float | None,
    high: float | None = None,
    snippet: str = "",
    predicted: bool = False,
) -> Posting:
    posting = make_posting(number)
    posting.salary_min, posting.salary_max = low, high
    posting.snippet = snippet
    posting.salary_is_predicted = predicted
    return posting


def stats_for(
    postings: list[Posting],
    hints: dict[str, PayPeriod] | None = None,
    country: str = "USD",
    report: str = "USD",
):
    return salary_stats(postings, hints or {}, country, report)


def annual(posting: Posting, hint: PayPeriod = "unknown", currency: str = "USD") -> str:
    return pay_period(posting, hint, currency)


# --- Period ---------------------------------------------------------------------------------


def test_hourly_pay_from_the_model_hint_is_annualised() -> None:
    hints: dict[str, PayPeriod] = {f"posting-{n}": "hourly" for n in range(5)}
    result = stats_for([paid(n, 40, 50) for n in range(5)], hints)
    assert result.stats.median == 45 * 2080


def test_hourly_pay_found_in_the_text() -> None:
    assert annual(paid(1, 40, 50, snippet="Pay: $40-50/hr, W2")) == "hourly"
    assert annual(paid(1, 40, 50, snippet="Paid per hour")) == "hourly"


def test_hourly_text_on_a_number_adzuna_already_made_yearly_is_annual() -> None:
    posting = paid(1, 156_000, 187_200, snippet="PAY RATE: $75-90/hour")
    assert annual(posting) == "annual"
    assert annual(posting, hint="hourly") == "annual"


def test_monthly_pay_from_text_or_size() -> None:
    assert annual(paid(1, 50_000, snippet="Rs 50,000 per month"), currency="INR") == "monthly"
    assert annual(paid(1, 60_000), currency="INR") == "monthly"
    hints: dict[str, PayPeriod] = {f"posting-{n}": "monthly" for n in range(5)}
    result = stats_for([paid(n, 50_000) for n in range(5)], hints, country="INR", report="INR")
    assert result.stats.median == 600_000


def test_words_that_are_not_about_pay_do_not_set_the_period() -> None:
    assert annual(paid(1, 90_000, snippet="Prepare monthly reports, 8 hours a day")) == "annual"


def test_bare_small_and_large_numbers_follow_the_currency_scale() -> None:
    assert annual(paid(1, 35)) == "hourly"
    assert annual(paid(1, 6_000)) == "monthly"
    assert annual(paid(1, 95_000)) == "annual"
    assert annual(paid(1, 1_200_000), currency="INR") == "annual"


# --- Which salaries count ------------------------------------------------------------------


def test_predicted_salaries_count_as_not_disclosed() -> None:
    real = [paid(n, 100_000 + n * 1_000) for n in range(5)]
    predicted = [paid(n, 80_000, predicted=True) for n in range(5, 8)]

    result = stats_for(real + predicted)

    assert result.stats.n_with_salary == 5
    assert result.stats.disclosure_share == pytest.approx(5 / 8)
    assert result.excluded == {PREDICTED: 3}


def test_missing_salaries_lower_the_disclosure_share_only() -> None:
    result = stats_for([paid(n, 100_000) for n in range(5)] + [paid(9, None)])
    assert result.stats.n_with_salary == 5
    assert result.stats.disclosure_share == pytest.approx(5 / 6)
    assert result.excluded == {}


def test_single_value_is_used_when_only_min_or_max_is_given() -> None:
    result = stats_for([paid(n, None, 100_000) for n in range(5)])
    assert result.stats.median == 100_000


def test_implausible_values_and_outliers_are_left_out_and_counted() -> None:
    normal = [paid(n, 100_000 + n * 2_000) for n in range(9)]
    outlier = paid(20, 600_000)
    impossible = paid(21, 5_000_000)

    result = stats_for([*normal, outlier, impossible])

    assert result.excluded == {IMPLAUSIBLE: 1, OUTLIER: 1}
    assert result.stats.n_with_salary == 9
    assert result.stats.median == 108_000
    assert result.stats.disclosure_share == pytest.approx(11 / 11)


def test_quartiles_and_median() -> None:
    values = [80_000, 90_000, 100_000, 110_000, 120_000]
    result = stats_for([paid(n, value) for n, value in enumerate(values)])
    assert (result.stats.p25, result.stats.median, result.stats.p75) == (90_000, 100_000, 110_000)


def test_fewer_than_five_salaries_give_no_median() -> None:
    result = stats_for([paid(n, 100_000) for n in range(4)])
    assert result.stats.sufficient is False
    assert result.stats.median is None and result.stats.p25 is None
    assert result.evidence_ids == []


def test_another_currency_uses_the_static_rate() -> None:
    result = stats_for([paid(n, 8_800_000) for n in range(5)], country="INR", report="USD")
    assert result.stats.currency == "USD"
    assert result.stats.median == pytest.approx(100_000)


def test_evidence_is_the_postings_paid_closest_to_the_median() -> None:
    values = [80_000, 90_000, 100_000, 110_000, 120_000, 101_000, 99_500]
    result = stats_for([paid(n, value) for n, value in enumerate(values)])
    assert result.evidence_ids[:3] == ["posting-2", "posting-6", "posting-5"]
