"""Build the agent graph from section 3: nodes, fixed edges and the five conditional edges.

The checkpointer and store are passed in, so the same graph runs with in-memory persistence
locally and in tests, and with a persistent one on a host (section 18).
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore

from scout import config
from scout.nodes.aggregate import aggregate
from scout.nodes.analyse_batch import analyse_batch
from scout.nodes.approve_plan import approve_plan
from scout.nodes.broaden import broaden
from scout.nodes.clarify import clarify
from scout.nodes.clean import clean
from scout.nodes.direct_fetch import direct_fetch
from scout.nodes.fetch_agent import fetch_agent
from scout.nodes.intake import intake
from scout.nodes.load_prefs import load_prefs
from scout.nodes.plan import plan
from scout.nodes.render import render
from scout.nodes.write_brief import write_brief
from scout.routing import (
    route_after_approval,
    route_after_clean,
    route_after_fetch_agent,
    route_after_intake,
    route_after_plan,
)
from scout.state import CHECKPOINT_TYPES, AgentState
from scout.tools import search_jobs


def build_graph(checkpointer: BaseCheckpointSaver, store: BaseStore) -> CompiledStateGraph:
    """Wire and compile the graph."""
    builder = StateGraph(AgentState)
    _add_nodes(builder)

    builder.add_edge(START, "load_prefs")
    builder.add_edge("load_prefs", "intake")
    builder.add_conditional_edges("intake", route_after_intake, ["plan", "clarify", "render"])
    builder.add_edge("clarify", "intake")
    builder.add_conditional_edges("plan", route_after_plan, ["approve_plan", "fetch_agent"])
    builder.add_conditional_edges(
        "approve_plan", route_after_approval, ["fetch_agent", "approve_plan"]
    )
    builder.add_conditional_edges("fetch_agent", route_after_fetch_agent, ["tools", "direct_fetch"])
    builder.add_edge("tools", "clean")
    builder.add_edge("direct_fetch", "clean")
    builder.add_conditional_edges(
        "clean", route_after_clean, ["broaden", "analyse_batch", "aggregate"]
    )
    builder.add_edge("broaden", "fetch_agent")
    builder.add_edge("analyse_batch", "aggregate")
    builder.add_edge("aggregate", "write_brief")
    builder.add_edge("write_brief", "render")
    builder.add_edge("render", END)

    return builder.compile(checkpointer=checkpointer, store=store)


def _add_nodes(builder: StateGraph) -> None:
    """Register every node under the name the routers and edges use."""
    builder.add_node("load_prefs", load_prefs)
    builder.add_node("intake", intake)
    builder.add_node("clarify", clarify)
    builder.add_node("plan", plan)
    builder.add_node("approve_plan", approve_plan)
    builder.add_node("fetch_agent", fetch_agent)
    builder.add_node("tools", ToolNode([search_jobs]))
    builder.add_node("direct_fetch", direct_fetch)
    builder.add_node("clean", clean)
    builder.add_node("broaden", broaden)
    builder.add_node("analyse_batch", analyse_batch)
    builder.add_node("aggregate", aggregate)
    builder.add_node("write_brief", write_brief)
    builder.add_node("render", render)


def make_persistence() -> tuple[MemorySaver, InMemoryStore]:
    """Return the checkpointer and store chosen by the PERSISTENCE setting (section 18)."""
    if config.PERSISTENCE != "memory":
        raise ValueError(
            f'PERSISTENCE="{config.PERSISTENCE}" is not available yet; use "memory". '
            "The Postgres option is added with the hosting decision (section 18)."
        )
    serializer = JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    return MemorySaver(serde=serializer), InMemoryStore()
