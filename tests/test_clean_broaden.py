"""clean (dedupe + lenient title filter) and broaden (the fixed widening ladder)."""

from typing import Any

from scout import config
from scout.nodes.broaden import broaden, without_seniority
from scout.nodes.clean import (
    DUPLICATE_ID,
    DUPLICATE_REPOST,
    EXCLUDED_TERM,
    TITLE_MISMATCH,
    clean,
)
from scout.schemas import Posting, SearchPlan
from tests.factories import make_posting, make_request


def plan_for(**overrides: Any) -> SearchPlan:
    fields: dict[str, Any] = {
        "title_variants": ["Data Analyst", "Senior Data Analyst"],
        "where": "Bangalore",
        "broader_titles": ["Analyst", "Reporting Analyst"],
        "broader_where": "Karnataka",
    }
    fields.update(overrides)
    return SearchPlan(**fields)


def state_for(postings: list[Posting], **overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "plan": plan_for(),
        "request": make_request(),
        "raw_postings": postings,
        "candidates": [],
        "retry_count": 0,
    }
    state.update(overrides)
    return state


def repost(posting: Posting, new_id: str, **changes: Any) -> Posting:
    return posting.model_copy(update={"id": new_id, **changes})


# --- clean ---------------------------------------------------------------------------------


async def test_clean_removes_the_same_id_and_reposts_of_the_same_job() -> None:
    first = make_posting(1)
    same_id = first.model_copy()
    reposted = repost(first, "new-id", title="data analyst ", location="Bangalore")
    other_city = repost(first, "pune-id", location="Pune, Maharashtra")

    result = await clean(state_for([first, same_id, reposted, other_city]))

    assert [posting.id for posting in result["candidates"]] == [first.id, "pune-id"]
    assert result["dropped"] == {DUPLICATE_ID: 1, DUPLICATE_REPOST: 1}


async def test_reposts_match_even_when_the_company_suffix_differs() -> None:
    first = make_posting(1, title="Analyst Planview Platform Data & Reporting")
    first.company = "Magna International, Inc"
    reposted = repost(first, "new-id", company="Magna International")
    other = repost(first, "pvt-id", company="Magna Technologies Pvt. Ltd.")

    result = await clean(state_for([first, reposted, other]))

    assert [posting.id for posting in result["candidates"]] == [first.id, "pvt-id"]
    assert result["dropped"] == {DUPLICATE_REPOST: 1}


async def test_clean_keeps_close_titles_and_drops_unrelated_ones() -> None:
    titles = ["Senior Data Analyst", "Data Analyst - SQL", "Lead Analyst, Data", "Staff Nurse"]
    postings = [make_posting(number, title=title) for number, title in enumerate(titles)]
    for posting in postings:
        posting.source_query = "Data Analyst"

    result = await clean(state_for(postings))

    kept = [posting.title for posting in result["candidates"]]
    assert kept == ["Senior Data Analyst", "Data Analyst - SQL", "Lead Analyst, Data"]
    assert result["dropped"] == {TITLE_MISMATCH: 1}


async def test_titles_the_model_chose_count_as_searched() -> None:
    posting = make_posting(1, title="Reporting Specialist")  # source_query is its own title
    result = await clean(state_for([posting]))
    assert result["candidates"] == [posting]


async def test_excluded_terms_match_whole_words_only() -> None:
    intern = make_posting(1, title="Data Analyst Intern")
    internal = make_posting(2, title="Internal Audit Data Analyst")
    plan = plan_for(exclude_terms=["intern"])

    result = await clean(state_for([intern, internal], plan=plan))

    assert result["candidates"] == [internal]
    assert result["dropped"] == {EXCLUDED_TERM: 1}


async def test_clean_note_explains_the_next_step() -> None:
    few = [make_posting(number) for number in range(3)]
    plenty = [make_posting(number) for number in range(config.MIN_CANDIDATES)]

    thin = (await clean(state_for(few)))["run_notes"][0]
    enough = (await clean(state_for(plenty)))["run_notes"][0]
    last = (await clean(state_for([], retry_count=config.MAX_BROADEN_RETRIES)))["run_notes"][0]

    assert thin.endswith(f"-> broaden (3 < {config.MIN_CANDIDATES}, retry 1)")
    assert enough.endswith("-> analyse_batch (1 parallel batches)")
    assert "-> aggregate" in last


# --- broaden -------------------------------------------------------------------------------


async def test_retry_one_adds_broader_titles_and_widens_dates_and_radius() -> None:
    result = await broaden(state_for([]))
    wider = result["plan"]

    assert result["retry_count"] == 1
    assert wider.title_variants == ["Data Analyst", "Analyst", "Reporting Analyst"]
    assert wider.max_days_old == config.BROADEN_MAX_DAYS_OLD[1]
    assert wider.distance_km == config.BROADEN_DISTANCE_KM
    assert wider.where == "Bangalore"
    assert "50 km around Bangalore" in result["run_notes"][0]


async def test_retry_one_keeps_broader_titles_within_the_cap() -> None:
    plan = plan_for(
        title_variants=["Data Analyst", "BI Analyst", "Business Data Analyst"],
        broader_titles=["Analyst", "Reporting Analyst"],
    )
    wider = (await broaden(state_for([], plan=plan)))["plan"]
    assert wider.title_variants == ["Data Analyst", "Analyst", "Reporting Analyst", "BI Analyst"]


async def test_retry_one_pads_to_two_titles_when_stripping_merges_them() -> None:
    plan = plan_for(broader_titles=[])
    wider = (await broaden(state_for([], plan=plan)))["plan"]
    assert wider.title_variants == ["Data Analyst", "Senior Data Analyst"]


async def test_retry_one_keeps_remote_in_every_title() -> None:
    plan = plan_for(title_variants=["Data Analyst remote", "Senior Data Analyst remote"], where="")
    request = make_request(location_scope="remote", where="")
    wider = (await broaden(state_for([], plan=plan, request=request)))["plan"]
    assert all("remote" in title for title in wider.title_variants)
    assert wider.distance_km == plan.distance_km, "no radius change without a city"


async def test_retry_two_widens_the_place() -> None:
    result = await broaden(state_for([], retry_count=1))
    wider = result["plan"]

    assert result["retry_count"] == 2
    assert (wider.where, wider.distance_km) == ("Karnataka", None)
    assert wider.max_days_old == config.BROADEN_MAX_DAYS_OLD[2]
    assert "area widened to Karnataka" in result["run_notes"][0]


async def test_retry_two_without_a_broader_place_searches_the_whole_country() -> None:
    plan = plan_for(broader_where="")
    result = await broaden(state_for([], plan=plan, retry_count=1))
    assert result["plan"].where == ""
    assert "all of IN" in result["run_notes"][0]


def test_seniority_words_are_removed_as_whole_words() -> None:
    assert without_seniority("Sr. Data Analyst") == "Data Analyst"
    assert without_seniority("Lead Data Analyst") == "Data Analyst"
    assert without_seniority("Internal Auditor") == "Internal Auditor"
    assert without_seniority("Data Analyst (Entry Level)") == "Data Analyst"
    assert without_seniority("Data Analyst - Senior") == "Data Analyst"
