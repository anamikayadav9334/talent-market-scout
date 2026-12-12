"""clean: remove duplicate postings and obvious mismatches. No LLM, no salary work.

Reads raw_postings (every round so far) and plan. Writes candidates, dropped, run_notes.

clean always starts again from every posting fetched so far, so its counts describe the
whole run, not just the last round. The title filter is lenient on purpose: it only removes
postings that share almost no words with any title searched; analyse_batch makes the real
relevance call.
"""

import re

from rapidfuzz import fuzz, utils

from scout.config import MIN_CANDIDATES, TITLE_MATCH_MIN_SCORE
from scout.routing import route_after_clean
from scout.schemas import Posting, SearchPlan
from scout.state import AgentState

# Keys in `dropped`; render shows them in the run notes.
DUPLICATE_ID = "duplicate id"
DUPLICATE_REPOST = "duplicate repost"
TITLE_MISMATCH = "title does not match the search"
EXCLUDED_TERM = "title has an excluded term"

# Legal endings that differ between reposts of one job ("Magna International, Inc").
COMPANY_SUFFIX = re.compile(
    r"(\s(inc|incorporated|llc|llp|ltd|limited|pvt|private|corp|corporation|co|plc|gmbh))+$"
)


async def clean(state: AgentState) -> dict:
    """Dedupe, then keep postings whose title is close to a searched title."""
    search_plan = state["plan"]
    assert search_plan is not None, "clean runs after a search"
    raw_postings = state["raw_postings"]

    unique, by_id, by_fingerprint = dedupe(raw_postings)
    searched = searched_titles(search_plan, unique)
    candidates: list[Posting] = []
    mismatched = excluded = 0
    for posting in unique:
        if has_excluded_term(posting.title, search_plan.exclude_terms):
            excluded += 1
        elif not matches_a_title(posting.title, searched):
            mismatched += 1
        else:
            candidates.append(posting)

    counts = {
        DUPLICATE_ID: by_id,
        DUPLICATE_REPOST: by_fingerprint,
        TITLE_MISMATCH: mismatched,
        EXCLUDED_TERM: excluded,
    }
    dropped = {reason: count for reason, count in counts.items() if count}
    next_step = describe_next_step({**state, "candidates": candidates})
    note = (
        f"clean: {len(raw_postings)} fetched, {by_id + by_fingerprint} duplicates, "
        f"{mismatched} off-title, {excluded} excluded, {len(candidates)} candidates -> {next_step}"
    )
    return {"candidates": candidates, "dropped": dropped, "run_notes": [note]}


def dedupe(postings: list[Posting]) -> tuple[list[Posting], int, int]:
    """Keep the first posting per id, then per title|company|city fingerprint (reposts)."""
    seen_ids: set[str] = set()
    seen_fingerprints: set[str] = set()
    unique: list[Posting] = []
    by_id = by_fingerprint = 0
    for posting in postings:
        if posting.id in seen_ids:
            by_id += 1
            continue
        seen_ids.add(posting.id)
        key = fingerprint(posting)
        if key in seen_fingerprints:
            by_fingerprint += 1
            continue
        seen_fingerprints.add(key)
        unique.append(posting)
    return unique, by_id, by_fingerprint


def fingerprint(posting: Posting) -> str:
    """norm(title)|norm(company)|norm(city): the same job reposted under a new id."""
    city = (posting.location or "").split(",")[0]
    company = COMPANY_SUFFIX.sub("", norm(posting.company or ""))
    return "|".join([norm(posting.title), company, norm(city)])


def norm(text: str) -> str:
    """Lowercase, punctuation to spaces (keeping + and # for C++ and C#), single spaces."""
    return " ".join(re.sub(r"[^\w+#]+", " ", text.lower()).split())


def searched_titles(search_plan: SearchPlan, postings: list[Posting]) -> list[str]:
    """Every title searched so far: the plan's variants plus what the model actually sent."""
    titles = [*search_plan.title_variants, *(posting.source_query for posting in postings)]
    return list(dict.fromkeys(title for title in titles if title))


def matches_a_title(title: str, searched: list[str]) -> bool:
    """Lenient fuzzy match: shares most words with at least one searched title."""
    return any(
        fuzz.token_set_ratio(title, query, processor=utils.default_process) >= TITLE_MATCH_MIN_SCORE
        for query in searched
    )


def has_excluded_term(title: str, exclude_terms: list[str]) -> bool:
    """True if any excluded term appears in the title as a whole word or phrase."""
    lowered = title.lower()
    return any(
        re.search(rf"(?<!\w){re.escape(term.lower().strip())}(?!\w)", lowered)
        for term in exclude_terms
        if term.strip()
    )


def describe_next_step(state: AgentState) -> str:
    """Say where the router will send the run and why, for the decision trail."""
    count = len(state["candidates"])
    route = route_after_clean(state)
    if route == "broaden":
        return f"broaden ({count} < {MIN_CANDIDATES}, retry {state['retry_count'] + 1})"
    if route == "aggregate":
        return "aggregate (no candidates to analyse, retries used up)"
    batches = f"analyse_batch ({len(route)} parallel batches)"
    if count < MIN_CANDIDATES:
        return f"{batches}, thin evidence but retries used up"
    return batches
