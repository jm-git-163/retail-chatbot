"""상태 스키마·리듀서 — 설계서 §2 와 graph_spec.state 그대로(tests/test_graph_structure.py 가 대조)."""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


def merge_by_id(a: list[dict] | None, b: list[dict] | None) -> list[dict]:
    """같은 id 는 나중 값, 순서 유지."""
    out = {x["id"]: x for x in (a or [])}
    out.update({x["id"]: x for x in (b or [])})
    return list(out.values())


def merge_variants(a: dict | None, b: dict | None) -> dict:
    """안 번호(str) → {variant, status, reason?}."""
    return {**(a or {}), **(b or {})}


def sum_usage(a: dict | None, b: dict | None) -> dict:
    """모델 호출마다 더한다. model 은 마지막 생성 호출 값."""
    a, b = a or {}, b or {}
    return {"model": b.get("model", a.get("model")),
            "prompt_tokens": a.get("prompt_tokens", 0) + b.get("prompt_tokens", 0),
            "completion_tokens": a.get("completion_tokens", 0) + b.get("completion_tokens", 0)}


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    request: dict
    intent: str
    classified_intent: str
    entities: dict
    scenario: str
    retrieved: Annotated[list[dict], merge_by_id]
    facts: Annotated[list[dict], merge_by_id]
    passed_units: Annotated[list[dict], operator.add]
    held_units: list[dict]
    critique: dict
    loop_count: int
    variant_retries: dict
    variants: Annotated[dict, merge_variants]
    warnings: Annotated[list[str], operator.add]
    citations: Annotated[list[dict], merge_by_id]
    needs_check: bool
    usage: Annotated[dict, sum_usage]
    trace: Annotated[list[dict], operator.add]


def seqno(state: dict) -> int:
    """다음 token seq = 지금까지 노드들이 보낸 token 수 합(trace.tokens)."""
    return sum(t.get("tokens", 0) for t in state.get("trace", []))
