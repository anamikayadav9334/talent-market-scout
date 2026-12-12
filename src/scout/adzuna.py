"""Async Adzuna client: bounded concurrent paging, retry with backoff, and a 24-hour disk cache.

Section 6 "Adzuna client". A client is opened per graph run, inside each tool call, because an
httpx.AsyncClient is tied to the event loop that created it, and the UI and CLI start a new
event loop for every user action (section 0b #2).
"""

import asyncio
import html
import json
import logging
import math
import re
import weakref
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import diskcache
import httpx
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from scout import config
from scout.schemas import Posting, SearchCount

logger = logging.getLogger(__name__)

# httpx logs full request URLs at INFO level, and Adzuna keys travel in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

# Token bucket shared by every Adzuna request in the process. It uses a thread lock and
# asyncio.sleep, so unlike asyncio primitives it is safe to share across event loops.
_rate_limiter = InMemoryRateLimiter(
    requests_per_second=config.ADZUNA_REQUESTS_PER_MINUTE / 60,
    check_every_n_seconds=config.RATE_LIMITER_CHECK_EVERY_S,
    max_bucket_size=config.ADZUNA_MAX_CONCURRENCY,
)

_semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)

_HTML_TAG = re.compile(r"<[^>]+>")


class AdzunaError(Exception):
    """Adzuna refused the request (missing or bad keys, bad parameters). Never retried."""


class AdzunaRetryableError(Exception):
    """A temporary failure (HTTP 429 or 5xx) that is worth retrying."""

    def __init__(self, status_code: int, retry_after_s: float | None) -> None:
        super().__init__(f"Adzuna returned HTTP {status_code}")
        self.status_code = status_code
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class SearchParams:
    """One Adzuna search. The fields mirror the search_jobs tool arguments."""

    title: str
    where: str
    country: str
    max_days_old: int
    max_results: int
    distance_km: int | None = None
    title_only: bool = False

    def query(self) -> dict[str, str | int]:
        """Adzuna query parameters, without credentials."""
        query: dict[str, str | int] = {
            "results_per_page": config.ADZUNA_PAGE_SIZE,
            "sort_by": "date",
            "max_days_old": self.max_days_old,
        }
        # Adzuna's "title_only" takes the keywords themselves and matches them in titles only.
        query["title_only" if self.title_only else "what"] = self.title
        if self.where:
            query["where"] = self.where
            if self.distance_km is not None:
                query["distance"] = self.distance_km
        # No what_exclude: Adzuna drops an ad that has the word anywhere in its text, which
        # lost most relevant ads. clean applies the plan's exclude terms to titles instead.
        return query


@dataclass(frozen=True)
class SearchResult:
    """One search's postings, newest first, with Adzuna's count of every match."""

    postings: list[Posting]
    counts: SearchCount


class AdzunaClient:
    """Adzuna search client. Open it with `async with` once per graph run."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        cache_dir: Path = config.ADZUNA_CACHE_DIR,
    ) -> None:
        self._app_id = config.get_secret("ADZUNA_APP_ID")
        self._app_key = config.get_secret("ADZUNA_APP_KEY")
        if not (self._app_id and self._app_key):
            raise AdzunaError(
                "Adzuna keys are missing. Set ADZUNA_APP_ID and ADZUNA_APP_KEY in .env "
                "or in the host's secrets."
            )
        self._transport = transport
        self._cache_dir = cache_dir
        self._http: httpx.AsyncClient | None = None
        self._cache: diskcache.Cache | None = None

    async def __aenter__(self) -> Self:
        self._http = httpx.AsyncClient(
            base_url=config.ADZUNA_BASE_URL,
            timeout=config.ADZUNA_TIMEOUT_S,
            transport=self._transport,
        )
        self._cache = diskcache.Cache(str(self._cache_dir))
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._http is not None:
            await self._http.aclose()
        if self._cache is not None:
            self._cache.close()

    async def fetch_pages(self, params: SearchParams) -> list[dict[str, Any]]:
        """Return the raw Adzuna pages for one search, newest postings first.

        Page 1 says how many results exist, so the remaining pages are requested together
        (bounded by the concurrency limit) and nothing past the last real page is requested.
        A later page that still fails after retries is skipped, keeping the pages we have.
        """
        first = await self._get_page(params, 1)
        wanted = math.ceil(params.max_results / config.ADZUNA_PAGE_SIZE)
        available = math.ceil(first.get("count", 0) / config.ADZUNA_PAGE_SIZE)
        last_page = min(wanted, available)
        if last_page <= 1 or _is_short(first):
            return [first]

        page_numbers = range(2, last_page + 1)
        later = await asyncio.gather(
            *(self._get_page(params, number) for number in page_numbers), return_exceptions=True
        )
        pages = [first]
        for number, page in zip(page_numbers, later, strict=True):
            if isinstance(page, BaseException):
                logger.warning("Adzuna page %d was skipped after retries: %s", number, page)
                continue
            pages.append(page)
            if _is_short(page):
                break
        return pages

    async def _get_page(self, params: SearchParams, page: int) -> dict[str, Any]:
        """Return one page from the disk cache, or fetch and cache it."""
        assert self._cache is not None, "use AdzunaClient with 'async with'"
        path = f"/{params.country}/search/{page}"
        query = params.query()
        cache_key = json.dumps({"path": path, "query": query}, sort_keys=True)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        async with _concurrency_limit():
            data = await self._get_with_retry(path, query)
        self._cache.set(cache_key, data, expire=config.ADZUNA_CACHE_TTL_S)
        return data

    async def _get_with_retry(self, path: str, query: dict[str, str | int]) -> dict[str, Any]:
        """Retry 429, 5xx and network errors with backoff; 400 and 401 fail at once."""
        retrying = AsyncRetrying(
            retry=retry_if_exception_type((AdzunaRetryableError, httpx.TransportError)),
            stop=stop_after_attempt(config.ADZUNA_MAX_RETRIES + 1),
            wait=_wait_before_retry,
            before_sleep=_log_retry,
            reraise=True,
        )
        return await retrying(self._get_once, path, query)

    async def _get_once(self, path: str, query: dict[str, str | int]) -> dict[str, Any]:
        """Make one request and sort the outcome into success, retryable or final error."""
        assert self._http is not None, "use AdzunaClient with 'async with'"
        await _rate_limiter.aacquire()
        credentials = {"app_id": self._app_id, "app_key": self._app_key}
        response = await self._http.get(path, params={**query, **credentials})
        status = response.status_code
        if status == httpx.codes.TOO_MANY_REQUESTS or status >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise AdzunaRetryableError(status, _retry_after_seconds(response))
        if status in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            raise AdzunaError(
                f"Adzuna rejected the API keys (HTTP {status}). "
                "Check ADZUNA_APP_ID and ADZUNA_APP_KEY."
            )
        if status >= httpx.codes.BAD_REQUEST:
            raise AdzunaError(
                f"Adzuna could not run this search (HTTP {status}). "
                "Check the country code and search terms."
            )
        return response.json()


async def fetch_postings(params: SearchParams, offline: bool = False) -> SearchResult:
    """Run one search with a fresh client: slim postings, newest first, and Adzuna's total.

    Offline (cli.py --offline, section 25 #10) replays the saved fixtures instead.
    """
    if offline:
        return offline_search(params)
    async with AdzunaClient() as client:
        pages = await client.fetch_pages(params)
    postings = postings_from_pages(pages, params.title)[: params.max_results]
    return search_result(params, postings, pages[0].get("count", 0))


def offline_search(params: SearchParams) -> SearchResult:
    """The whole saved search for the same country, whatever the title or other filters.

    Every title search replays the same saved answer and clean removes the repeats. Cutting
    each replay to max_results would hand every search the same newest few postings, so an
    offline run would only ever see a slice of the sample. Only the sample searches were
    saved, so other countries return nothing offline.
    """
    postings: list[Posting] = []
    total = 0
    for path in sorted(config.FIXTURE_DIR.glob("*.json")):
        fixture = json.loads(path.read_text())
        if fixture["params"]["country"] == params.country:
            postings += postings_from_pages(fixture["pages"], params.title)
            total += fixture["pages"][0].get("count", 0)
    return search_result(params, postings, total)


def search_result(params: SearchParams, postings: list[Posting], total: int) -> SearchResult:
    """Postings with their counts; the total is never below what was actually downloaded."""
    counts = SearchCount(
        title=params.title,
        max_days_old=params.max_days_old,
        fetched=len(postings),
        total=max(total, len(postings)),
    )
    return SearchResult(postings=postings, counts=counts)


def postings_from_pages(pages: list[dict[str, Any]], source_query: str) -> list[Posting]:
    """Turn raw Adzuna pages into Postings, skipping malformed results."""
    postings = []
    for page in pages:
        for raw in page.get("results", []):
            posting = to_posting(raw, source_query)
            if posting is not None:
                postings.append(posting)
    return postings


def to_posting(raw: dict[str, Any], source_query: str) -> Posting | None:
    """Map one raw Adzuna result to a Posting, or None if it lacks an id, title or date."""
    try:
        return Posting(
            id=str(raw["id"]),
            title=_plain_text(raw["title"]),
            company=(raw.get("company") or {}).get("display_name"),
            location=(raw.get("location") or {}).get("display_name"),
            created=_parse_utc(raw["created"]),
            salary_min=raw.get("salary_min"),
            salary_max=raw.get("salary_max"),
            salary_is_predicted=str(raw.get("salary_is_predicted", "0")) == "1",
            contract_time=raw.get("contract_time"),
            snippet=_plain_text(raw.get("description", "")),
            url=public_url(raw.get("redirect_url", "")),
            source_query=source_query,
        )
    except (KeyError, ValueError, ValidationError) as error:
        logger.info("Skipped a malformed Adzuna result: %s", error)
        return None


def public_url(url: str) -> str:
    """Remove Adzuna's utm_* tracking parameters; utm_source carries our app id."""
    parts = urlsplit(url)
    kept = [(key, value) for key, value in parse_qsl(parts.query) if not key.startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def _concurrency_limit() -> asyncio.Semaphore:
    """Return the current event loop's semaphore.

    asyncio semaphores cannot be shared between event loops, and each graph run has its own
    loop, so this caps the concurrent Adzuna requests of one run.
    """
    loop = asyncio.get_running_loop()
    if loop not in _semaphores:
        _semaphores[loop] = asyncio.Semaphore(config.ADZUNA_MAX_CONCURRENCY)
    return _semaphores[loop]


def _wait_before_retry(retry_state: RetryCallState) -> float:
    """Wait as long as Retry-After asks (capped), otherwise exponential backoff with jitter."""
    error = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(error, AdzunaRetryableError) and error.retry_after_s is not None:
        return min(error.retry_after_s, config.ADZUNA_RETRY_AFTER_MAX_S)
    backoff = wait_exponential_jitter(
        initial=config.ADZUNA_BACKOFF_INITIAL_S, max=config.ADZUNA_BACKOFF_MAX_S
    )
    return backoff(retry_state)


def _log_retry(retry_state: RetryCallState) -> None:
    """Log each retry without the URL, which contains the API keys."""
    error = retry_state.outcome.exception() if retry_state.outcome else None
    logger.warning("Adzuna request failed (%s); retry %d", error, retry_state.attempt_number)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Read a Retry-After header given in seconds; other formats fall back to backoff."""
    try:
        return float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None


def _is_short(page: dict[str, Any]) -> bool:
    """A page with fewer than a full page of results is the last one."""
    return len(page.get("results", [])) < config.ADZUNA_PAGE_SIZE


def _parse_utc(value: str) -> datetime:
    """Parse an Adzuna timestamp as a timezone-aware UTC datetime (section 25 #9)."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _plain_text(text: str) -> str:
    """Strip the HTML highlighting Adzuna puts in titles and snippets."""
    return html.unescape(_HTML_TAG.sub("", text)).strip()
