"""The TravelMate workflow as a LangGraph state graph (supervisor architecture).

    START -> supervisor -> { coordinator | ask_user | [destination, flights, hotels, weather, discovery] (parallel)
                             | budget | itinerary | critic | revise | final | END }
    every worker -> supervisor

The supervisor is a pure function of the state (see supervisor.py). The graph owns control flow, persistence and
interruption; the agents own the work.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.langgraph.deps import GraphDeps
from app.agents.langgraph.nodes import Nodes
from app.agents.langgraph.state import RESEARCH_NODES, PlanState

WORKERS = ("coordinator", "ask_user", *RESEARCH_NODES, "budget", "itinerary", "critic", "revise", "final")
# Each loop of the supervisor is one step; this bounds a runaway graph independently of max_revisions.
RECURSION_LIMIT = 80


def build_graph(
    deps: GraphDeps, checkpointer: BaseCheckpointSaver[Any] | None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    nodes = Nodes(deps)
    graph = StateGraph(PlanState)
    graph.add_node("supervisor", nodes.supervisor)
    for name in WORKERS:
        graph.add_node(name, getattr(nodes, name))
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", lambda state: state["next"], [*WORKERS, END])
    for name in WORKERS:
        graph.add_edge(name, "supervisor")
    return graph.compile(checkpointer=checkpointer)


def run_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
