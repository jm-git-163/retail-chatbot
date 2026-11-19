"""그래프 — StateGraph + 노드가 돌려주는 Command(goto, update)(설계서 G-1). langgraph-supervisor 는 쓰지 않는다.

노드·간선은 graph_spec.json(nodes[].next, entry)과 같다: 각 노드 함수의 반환 힌트 Command[Literal[...]] 가 간선을 선언하고,
tests/test_graph_structure.py 가 draw_mermaid() 간선 = graph_spec next 를 검사한다.
체크포인터 없이 컴파일한다(요청 하나 = astream 하나, thread_id 를 쓰지 않음 — 나중에 붙이면 thread_id = request_id, 설계서 §2).
"""
from __future__ import annotations

from langgraph.graph import START, StateGraph

from . import spec
from .agents.critic import critic
from .agents.responder import clarify, out_of_scope, responder
from .agents.router import router
from .agents.workers import worker
from .state import AgentState


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("router", router)
    for w in spec.workers():
        g.add_node(w, worker(w))
    g.add_node("critic", critic)
    g.add_node("clarify", clarify)
    g.add_node("out_of_scope", out_of_scope)
    g.add_node("responder", responder)
    g.add_edge(START, spec.graph_spec()["entry"])
    return g.compile()


def run_config(ctx) -> dict:
    """그래프 전체 recursion_limit(graph_spec.limits.graph_recursion_limit = 25)과 요청 문맥."""
    return {"recursion_limit": spec.limits()["graph_recursion_limit"], "configurable": {"ctx": ctx}}


def initial_state(request: dict) -> dict:
    return {"request": request, "messages": [{"role": "user", "content": request["message"]}]}
