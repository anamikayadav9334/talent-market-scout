"""Test data builders (postings, requests) and helpers for running the compiled graph."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from langchain_core.rate_limiters import InMemoryRateLimiter
from langgraph.graph.state import CompiledStateGraph

from scout import adzuna, config
from scout.adzuna import SearchParams, SearchResult
from scout.schemas import ParsedRequest, Posting, SearchCount

TEST_NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
FAST_REQUESTS_PER_SECOND = 1000


class FrozenClock(datetime):
    """A datetime whose now() is always TEST_NOW, so ages in tests are exact."""

    @classmethod
    def now(cls, tz: Any = None) -> "FrozenClock":
        return cls.fromtimestamp(TEST_NOW.timestamp(), tz=tz or UTC)


def make_posting(number: int, days_old: int = 1, title: str = "Data Analyst") -> Posting:
    """A posting with a unique id, created `days_old` days before TEST_NOW."""
    return Posting(
        id=f"posting-{number}",
        title=title,
        company=f"Company {number}",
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


def fake_fetch(per_search: int, total: int | None = None) -> Callable[..., Awaitable[SearchResult]]:
    """A stand-in for adzuna.fetch_postings that returns the same few postings every time.
    Adzuna reports `total` matches per search, or no more than were returned."""

    async def fetch(params: SearchParams, offline: bool = False) -> SearchResult:
        postings = [make_posting(number, title=params.title) for number in range(per_search)]
        counts = SearchCount(
            title=params.title, max_days_old=params.max_days_old, fetched=per_search,
            total=total or per_search,
        )  # fmt: skip
        return SearchResult(postings=postings, counts=counts)

    return fetch


def new_thread(**configurable: Any) -> dict[str, Any]:
    """A fresh thread that reads the saved Adzuna fixtures instead of the live API."""
    return {"configurable": {"thread_id": str(uuid.uuid4()), "offline": True, **configurable}}


async def run(
    graph: CompiledStateGraph, graph_input: Any, thread: dict[str, Any]
) -> tuple[list[str], tuple]:
    """Stream one invocation; return the nodes that ran, in order, and any interrupts."""
    nodes: list[str] = []
    interrupts: tuple = ()
    async for part in graph.astream(graph_input, thread, stream_mode="updates", version="v2"):
        for name, update in part["data"].items():
            if name == "__interrupt__":
                interrupts = update
            else:
                nodes.append(name)
    return nodes, interrupts


async def final_state(graph: CompiledStateGraph, thread: dict[str, Any]) -> dict[str, Any]:
    snapshot = await graph.aget_state(thread)
    assert snapshot.next == (), "the run should have reached END"
    return snapshot.values


# --- Adzuna over a mock transport -----------------------------------------------------------


def make_adzuna_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """No rate-limit waits and no backoff, so retry tests run instantly."""
    fast_limiter = InMemoryRateLimiter(requests_per_second=FAST_REQUESTS_PER_SECOND)
    monkeypatch.setattr(adzuna, "_rate_limiter", fast_limiter)
    monkeypatch.setattr(config, "ADZUNA_BACKOFF_INITIAL_S", 0)
    monkeypatch.setattr(config, "ADZUNA_BACKOFF_MAX_S", 0)


def raw_result(number: int, **overrides: Any) -> dict[str, Any]:
    """A raw Adzuna result shaped like the real API's."""
    result = {
        "id": str(number),
        "title": "<strong>Data</strong> Analyst",
        "company": {"display_name": f"Company {number}"},
        "location": {"display_name": "Bangalore, Karnataka"},
        "created": "2026-12-01T10:00:00Z",
        "salary_min": 800000,
        "salary_max": 1200000,
        "salary_is_predicted": "0",
        "contract_time": "full_time",
        "description": "SQL &amp; Python, dashboards in Power BI",
        "redirect_url": f"https://www.adzuna.in/details/{number}?utm_medium=api&utm_source=test-id",
    }
    result.update(overrides)
    return result
