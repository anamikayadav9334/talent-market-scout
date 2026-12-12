"""Test data builders: realistic postings and parsed requests."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from scout.adzuna import SearchParams
from scout.schemas import ParsedRequest, Posting

TEST_NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


def make_posting(number: int, days_old: int = 1, title: str = "Data Analyst") -> Posting:
    """A posting with a unique id, created `days_old` days before TEST_NOW."""
    return Posting(
        id=f"posting-{number}",
        title=title,
        company=f"Company {number % 7}",
        location="Bangalore, Karnataka",
        created=TEST_NOW - timedelta(days=days_old),
        salary_min=800000,
        salary_max=1200000,
        snippet="SQL, Python and Power BI dashboards.",
        url=f"https://www.adzuna.in/details/{number}",
        source_query=title,
    )


def make_request(**overrides: Any) -> ParsedRequest:
    """A clear, supported request for Data Analyst in Bangalore, with optional changes."""
    fields: dict[str, Any] = {
        "role": "Data Analyst",
        "normalised_title": "Data Analyst",
        "location_raw": "Bangalore",
        "where": "Bangalore",
        "where_aliases": ["Bengaluru"],
        "location_scope": "city",
        "country_code": "in",
        "country_supported": True,
        "currency": "INR",
        "is_clear": True,
    }
    fields.update(overrides)
    return ParsedRequest(**fields)


def fake_fetch(per_search: int) -> Callable[..., Awaitable[list[Posting]]]:
    """A stand-in for adzuna.fetch_postings that returns the same few postings every time."""

    async def fetch(params: SearchParams, offline: bool = False) -> list[Posting]:
        return [make_posting(number, title=params.title) for number in range(per_search)]

    return fetch
