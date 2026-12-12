"""Adzuna client behaviour against a mock HTTP transport: mapping, paging, retries and cache."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.rate_limiters import InMemoryRateLimiter

from scout import adzuna, config
from scout.adzuna import AdzunaClient, AdzunaError, SearchParams, postings_from_pages

FAST_REQUESTS_PER_SECOND = 1000


@pytest.fixture(autouse=True)
def fast_and_keyed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake keys, no rate-limit waits and no backoff, so tests are quick and offline."""
    monkeypatch.setenv("ADZUNA_APP_ID", "test-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-key")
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


def page_of(count: int, start: int, size: int) -> dict[str, Any]:
    return {"count": count, "results": [raw_result(start + offset) for offset in range(size)]}


def params(max_results: int = 200) -> SearchParams:
    return SearchParams(
        title="Data Analyst", where="Bangalore", country="in", max_days_old=30,
        max_results=max_results, distance_km=25,
    )  # fmt: skip


def client_with(
    handler: Callable[[httpx.Request], httpx.Response], cache_dir: Path
) -> AdzunaClient:
    return AdzunaClient(transport=httpx.MockTransport(handler), cache_dir=cache_dir)


def test_maps_raw_results_to_slim_postings() -> None:
    page = {"results": [raw_result(1, salary_is_predicted="1"), {"title": "no id"}]}
    postings = postings_from_pages([page], source_query="Data Analyst")
    assert len(postings) == 1, "the malformed result is skipped"
    posting = postings[0]
    assert posting.title == "Data Analyst"
    assert posting.snippet == "SQL & Python, dashboards in Power BI"
    assert posting.salary_is_predicted is True
    assert posting.created.tzinfo is not None
    assert posting.source_query == "Data Analyst"
    assert posting.url == "https://www.adzuna.in/details/1", "tracking parameters are removed"


async def test_fetches_only_the_pages_that_exist(tmp_path: Path) -> None:
    requested_pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.path.rsplit("/", 1)[-1])
        requested_pages.append(page)
        size = 20 if page == 3 else config.ADZUNA_PAGE_SIZE
        return httpx.Response(200, json=page_of(120, page * 100, size))

    async with client_with(handler, tmp_path) as client:
        pages = await client.fetch_pages(params(max_results=200))

    assert sorted(requested_pages) == [1, 2, 3]
    assert sum(len(page["results"]) for page in pages) == 120


async def test_retries_429_then_succeeds(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json=page_of(1, 0, 1))

    async with client_with(handler, tmp_path) as client:
        pages = await client.fetch_pages(params())

    assert calls == 2
    assert len(pages[0]["results"]) == 1


async def test_bad_keys_fail_fast_without_retry(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401)

    async with client_with(handler, tmp_path) as client:
        with pytest.raises(AdzunaError, match="rejected the API keys"):
            await client.fetch_pages(params())
    assert calls == 1


async def test_second_identical_search_comes_from_cache(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=page_of(1, 0, 1))

    for _ in range(2):
        async with client_with(handler, tmp_path) as client:
            await client.fetch_pages(params())
    assert calls == 1


def test_missing_keys_give_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADZUNA_APP_ID")
    with pytest.raises(AdzunaError, match="keys are missing"):
        AdzunaClient()


def test_saved_fixtures_hold_no_tracking_ids() -> None:
    for path in config.PROJECT_ROOT.joinpath("tests", "fixtures").glob("*.json"):
        assert "utm_source" not in path.read_text(), path.name
