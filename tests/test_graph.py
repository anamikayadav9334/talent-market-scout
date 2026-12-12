"""End-to-end runs of the compiled graph on saved fixtures: pauses, resumes, loops, dead ends."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from scout import adzuna, config
from scout.graph import build_graph, make_persistence
from scout.nodes.load_prefs import PREFS_KEY, prefs_namespace
from scout.state import initial_state
from tests.factories import fake_fetch
from tests.fakes import FakeLLM


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    return FakeLLM().install(monkeypatch)


@pytest.fixture
def graph() -> CompiledStateGraph:
    return build_graph(*make_persistence())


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


async def test_clear_request_reaches_end_without_pausing(graph: CompiledStateGraph) -> None:
    thread = new_thread()
    nodes, interrupts = await run(graph, initial_state("Data Analyst, Bangalore", "demo"), thread)

    assert interrupts == ()
    assert "clarify" not in nodes
    assert nodes.index("fetch_agent") < nodes.index("tools") < nodes.index("clean")
    state = await final_state(graph, thread)
    assert state["raw_postings"], "the tool's Command update reached raw_postings"
    assert state["brief"] is not None
    assert state["clarifications"] == []


async def test_ambiguous_request_pauses_and_resumes_on_the_same_thread(
    graph: CompiledStateGraph,
) -> None:
    thread = new_thread()
    nodes, interrupts = await run(graph, initial_state("Engineer, Texas", "demo"), thread)

    assert nodes[-1] == "intake"
    questions = interrupts[0].value["questions"]
    assert 1 <= len(questions) <= config.MAX_QUESTIONS
    paused = await graph.aget_state(thread)
    assert paused.next == ("clarify",)

    nodes, interrupts = await run(graph, Command(resume=["Software", "Austin"]), thread)

    assert interrupts == ()
    assert nodes[:2] == ["clarify", "intake"]
    state = await final_state(graph, thread)
    assert [qa.answer for qa in state["clarifications"]] == ["Software", "Austin"]
    assert state["request"].normalised_title == "Software Engineer"
    assert state["request"].where == "Austin"
    assert state["brief"] is not None


async def test_vague_answers_stop_asking_after_two_rounds(graph: CompiledStateGraph) -> None:
    thread = new_thread()
    _, interrupts = await run(graph, initial_state("Engineer, Texas", "demo"), thread)
    _, interrupts = await run(graph, Command(resume=["", ""]), thread)
    assert interrupts, "a blank answer gets one more round"
    _, interrupts = await run(graph, Command(resume=["", ""]), thread)

    assert interrupts == ()
    state = await final_state(graph, thread)
    assert state["clarify_rounds"] == config.MAX_CLARIFY_ROUNDS
    assert state["brief"] is not None


async def test_unsupported_country_ends_with_an_explanation(graph: CompiledStateGraph) -> None:
    thread = new_thread()
    await run(graph, initial_state("Data Analyst, Lagos", "demo"), thread)
    await run(graph, Command(resume=[""]), thread)
    nodes, interrupts = await run(graph, Command(resume=[""]), thread)

    assert interrupts == ()
    assert nodes[-2:] == ["intake", "render"]
    state = await final_state(graph, thread)
    assert state["plan"] is None, "no search quota was spent"
    assert "no postings for Lagos" in state["brief"].summary


async def test_zero_candidates_reaches_end(
    graph: CompiledStateGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adzuna, "fetch_postings", fake_fetch(0))
    thread = new_thread()
    nodes, _ = await run(graph, initial_state("Data Analyst, Bangalore", "demo"), thread)

    assert "analyse_batch" not in nodes
    assert nodes[-4:] == ["clean", "aggregate", "write_brief", "render"]
    state = await final_state(graph, thread)
    assert state["retry_count"] == config.MAX_BROADEN_RETRIES
    assert state["stats"].relevant == 0
    assert state["brief"] is not None


async def test_broaden_loop_stops_after_two_retries(
    graph: CompiledStateGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adzuna, "fetch_postings", fake_fetch(2))
    thread = new_thread()
    nodes, _ = await run(graph, initial_state("Data Analyst, Bangalore", "demo"), thread)

    assert nodes.count("broaden") == config.MAX_BROADEN_RETRIES
    assert nodes.count("fetch_agent") == config.MAX_BROADEN_RETRIES + 1
    assert "analyse_batch" in nodes, "thin evidence still gets analysed after the last retry"
    state = await final_state(graph, thread)
    assert state["retry_count"] == config.MAX_BROADEN_RETRIES
    assert len(state["candidates"]) < config.MIN_CANDIDATES
    assert state["brief"] is not None


async def test_invalid_plan_edit_returns_to_approval(graph: CompiledStateGraph) -> None:
    thread = new_thread(require_plan_approval=True)
    _, interrupts = await run(graph, initial_state("Data Analyst, Bangalore", "demo"), thread)
    assert "plan" in interrupts[0].value

    _, interrupts = await run(graph, Command(resume={"plan": {"title_variants": ["X"]}}), thread)
    assert "title_variants" in interrupts[0].value["error"]

    edit = {"plan": {"title_variants": ["Data Analyst", "BI Analyst"]}}
    nodes, interrupts = await run(graph, Command(resume=edit), thread)
    assert interrupts == ()
    assert nodes[:2] == ["approve_plan", "fetch_agent"]
    state = await final_state(graph, thread)
    assert state["plan"].title_variants == ["Data Analyst", "BI Analyst"]


async def test_load_prefs_reads_the_store() -> None:
    checkpointer, store = make_persistence()
    await store.aput(prefs_namespace("asha"), PREFS_KEY, {"currency": "USD"})
    graph = build_graph(checkpointer, store)
    thread = new_thread()
    await run(graph, initial_state("Data Analyst, Bangalore", "asha"), thread)
    state = await final_state(graph, thread)
    assert state["prefs"].currency == "USD"


async def test_preferences_saved_by_one_run_are_used_by_the_next(output_in_tmp: Path) -> None:
    graph = build_graph(*make_persistence())
    first, second = new_thread(), new_thread()

    await run(graph, initial_state("Data Analyst, Bangalore", "asha"), first)
    await run(graph, initial_state("Data Analyst, Bangalore", "asha"), second)

    state = await final_state(graph, second)
    assert state["prefs"].country_code == "in"
    assert state["run_notes"][0] == "load_prefs: using saved preferences {'country_code': 'in'}"
    assert len(list(output_in_tmp.glob("*/brief.md"))) == 2, "each run has its own folder"
