"""Pure logic behind the web app: request text, plan edits, the step tracker, stream updates."""

import pytest

from scout import config
from scout.graph import build_graph, make_persistence
from scout.render import count
from scout.schemas import SearchCount, SearchPlan
from scout.state import initial_state
from tests.factories import make_request, new_thread
from tests.fakes import FakeLLM
from ui.inputs import LOCAL_CURRENCY, RequestChoices, compose_request, plan_changes
from ui.run import as_updates, stream_run
from ui.tracker import Tracker, batch_count, next_node, record, step_status, tracker_html


def choices(**overrides: object) -> RequestChoices:
    fields: dict = {
        "text": "Data Analyst, Bangalore",
        "seniority": None,
        "work_mode": None,
        "currency": LOCAL_CURRENCY,
    }
    return RequestChoices(**{**fields, **overrides})


# --- Request text ----------------------------------------------------------------------------


def test_request_without_options_is_left_as_typed() -> None:
    assert compose_request(choices(), saved_currency=None) == "Data Analyst, Bangalore"


def test_options_become_sentences_intake_can_read() -> None:
    text = compose_request(
        choices(seniority="Senior", work_mode="Remote", currency="USD"), saved_currency=None
    )
    assert text == "Data Analyst, Bangalore. Seniority: senior. Remote roles only. Salaries in USD."


def test_local_currency_is_spelled_out_only_to_override_a_saved_one() -> None:
    assert "local currency" not in compose_request(choices(), saved_currency=None)
    assert compose_request(choices(), saved_currency="USD").endswith(
        "Salaries in the local currency."
    )


def test_longest_request_fits_under_the_cap() -> None:
    longest = choices(
        text="x" * config.REQUEST_FIELD_CHARS, seniority="Senior", work_mode="On-site"
    )
    assert len(compose_request(longest, saved_currency="USD")) <= config.MAX_REQUEST_CHARS


# --- Plan edits ------------------------------------------------------------------------------


def test_plan_changes_keeps_only_edited_fields() -> None:
    plan = SearchPlan(title_variants=["Data Analyst", "BI Analyst"], where="Bangalore").model_dump()
    edited = {
        "title_variants": "Data Analyst\n\n BI Analyst \n",
        "where": "Bengaluru",
        "max_days_old": plan["max_days_old"],
    }
    assert plan_changes(plan, edited) == {"where": "Bengaluru"}


# --- Step tracker ----------------------------------------------------------------------------


def test_tracker_follows_the_run_note_arrow_to_the_next_step() -> None:
    tracker = Tracker()
    record(tracker, "load_prefs", [{"run_notes": ["load_prefs: no saved preferences"]}])
    record(
        tracker,
        "intake",
        [
            {
                "request": make_request(),
                "pending_questions": [],
                "run_notes": ["intake: ... -> plan"],
            }
        ],
    )

    assert tracker.active == "Planning"
    assert step_status(tracker, "Understanding") == "done"
    assert step_status(tracker, "Clarifying") == "skipped"
    assert step_status(tracker, "Planning") == "active"
    assert step_status(tracker, "Writing") == "pending"


def test_tracker_counts_fetched_postings_and_batches() -> None:
    tracker = Tracker()
    record(tracker, "tools", [{"raw_postings": [object()] * 50}, {"messages": []}])
    record(tracker, "tools", [{"raw_postings": [object()] * 30}])
    candidates = [object()] * 85
    clean_update = {
        "candidates": candidates,
        "dropped": {"duplicate id": 3, "duplicate repost": 2},
        "run_notes": ["clean: ... -> analyse_batch (3 parallel batches)"],
    }
    record(tracker, "clean", [clean_update])
    record(tracker, "analyse_batch", [{"extractions": []}])

    assert tracker.details["Fetching"] == "80 postings fetched"
    assert tracker.details["Cleaning"] == "85 kept, 5 duplicates removed"
    assert tracker.details["Analysing"] == "batch 1 / 3"
    assert batch_count(len(candidates)) == 3


def test_tracker_shows_how_many_matches_adzuna_has_when_a_search_is_capped() -> None:
    """LangGraph streams each tool call's update split by key, so a search's count arrives
    after its postings, and the last search's count after the last postings."""
    tracker = Tracker()
    pieces = []
    for total in (1283, 238, 234):
        counts = [SearchCount(title="Engineer", max_days_old=30, fetched=67, total=total)]
        pieces += [{"raw_postings": [object()] * 67}, {"search_counts": counts}, {"messages": []}]
    record(tracker, "tools", pieces)
    assert tracker.details["Fetching"] == "201 of 1,755 matches fetched"


async def test_tracker_fetch_count_matches_the_run_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen live: the tracker said 1,521 matches while the brief said 1,755."""
    FakeLLM().install(monkeypatch)
    graph = build_graph(*make_persistence())
    thread = new_thread()
    tracker = Tracker()
    await stream_run(
        graph,
        initial_state("Data Analyst, Bangalore", "demo"),
        thread,
        lambda node, updates: record(tracker, node, updates),
    )
    state = (await graph.aget_state(thread)).values
    fetched = len(state["raw_postings"])
    matching = sum(counts.total for counts in state["search_counts"])
    assert matching > fetched, "the saved Bangalore search has more matches than postings"
    assert tracker.details["Fetching"] == f"{count(fetched)} of {count(matching)} matches fetched"


def test_waiting_step_says_what_it_waits_for() -> None:
    tracker = Tracker(active="Clarifying", waiting="Clarifying", path=["load_prefs", "intake"])
    assert step_status(tracker, "Clarifying") == "waiting"
    assert "waiting for your answers" in tracker_html(tracker)


def test_next_node_reads_the_last_arrow() -> None:
    notes = ["clean: 12 candidates -> broaden (12 < 30, retry 1)"]
    assert next_node([{"run_notes": notes}]) == "broaden"
    assert next_node([{"run_notes": ["load_prefs: no saved preferences"]}]) is None


def test_stream_updates_are_always_a_list_of_dicts() -> None:
    assert as_updates({"a": 1}) == [{"a": 1}]
    assert as_updates([{"a": 1}, "not a dict"]) == [{"a": 1}]
    assert as_updates(None) == []
