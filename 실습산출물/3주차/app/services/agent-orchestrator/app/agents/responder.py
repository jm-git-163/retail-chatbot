"""템플릿 노드(clarify·out_of_scope)와 responder(done 조립) — 설계서 §3·§7.2.

clarify·out_of_scope 는 이벤트 노드 이름이 responder 다: 템플릿 노드가 agent{responder, start} 를 보내고,
responder 노드가 agent{responder, end} 와 done 을 보낸다.
"""
from __future__ import annotations

import time
from typing import Any, Literal

from langgraph.graph import END
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from .. import spec
from ..context import ctx_of
from ..state import seqno
from .workers import emit

OOS_TEXT = {
    "payment": "결제·환불은 챗봇이 처리할 수 없어요. 마이페이지 또는 상담원을 이용해 주세요.",
    "order": "주문 생성·변경·취소는 챗봇이 처리할 수 없어요. 마이페이지 또는 상담원을 이용해 주세요.",
    "return": "반품·교환 접수는 챗봇이 처리할 수 없어요. 마이페이지에서 신청하거나 상담원을 이용해 주세요.",
    "stock": "실시간 재고는 챗봇이 확인할 수 없어요. 상품 페이지에서 확인해 주세요.",
    "delivery": "배송 위치 조회는 챗봇이 할 수 없어요. 마이페이지 주문 내역에서 확인해 주세요.",
    "personal": "개인정보는 챗봇이 조회하지 않아요. 마이페이지에서 확인해 주세요.",
    "customer_s4": "홍보 문구 생성은 마케터 모드에서만 쓸 수 있어요. 상품·할인·정책 질문은 도와드릴게요.",
}


def clarify(state: dict, config: RunnableConfig) -> Any:
    t0 = time.perf_counter()
    emit({"type": "agent", "node": spec.node("clarify")["event_node"], "status": "start"})
    cands = (state.get("entities") or {}).get("candidates") or []
    if cands:
        text = "어떤 상품을 말씀하시나요? " + " ".join(f"{i}) {c}" for i, c in enumerate(cands, start=1))
    else:
        text = "상품 추천·할인·배송/반품 정책 중 무엇을 도와드릴까요?"
    emit({"type": "token", "seq": seqno(state), "text": text})
    return Command(goto="responder", update={"needs_check": False,
                                             "trace": [{"node": "clarify", "tokens": 1, "ms": int((time.perf_counter() - t0) * 1000)}]})


def out_of_scope(state: dict, config: RunnableConfig) -> Any:
    t0 = time.perf_counter()
    emit({"type": "agent", "node": spec.node("out_of_scope")["event_node"], "status": "start"})
    reason = (state.get("entities") or {}).get("oos_reason") or "payment"
    emit({"type": "token", "seq": seqno(state), "text": OOS_TEXT.get(reason, OOS_TEXT["payment"])})
    return Command(goto="responder", update={"needs_check": False,
                                             "trace": [{"node": "out_of_scope", "tokens": 1, "ms": int((time.perf_counter() - t0) * 1000)}]})


def responder(state: dict, config: RunnableConfig) -> Any:
    ctx = ctx_of(config)
    rnode = spec.node("responder")["event_node"]
    last = (state.get("trace") or [{}])[-1].get("node")
    if spec.graph_spec()["nodes"].get(last, {}).get("kind") != "template":
        emit({"type": "agent", "node": rnode, "status": "start"})
    emit({"type": "agent", "node": rnode, "status": "end"})
    done: dict = {"type": "done", "intent": spec.event_intent(state.get("intent"), state.get("classified_intent")),
                  "citations": [c["id"] for c in state.get("citations") or []],
                  "needs_check": bool(state.get("needs_check")), "request_id": ctx.request_id}
    if state.get("warnings"):
        done["warnings"] = list(state["warnings"])
    if state.get("variants"):
        done["variants"] = [state["variants"][k] for k in sorted(state["variants"], key=int)]
    usage = dict(state.get("usage") or {})
    for t in state.get("trace") or []:            # router(chat-small) 토큰도 더한다(설계서 §2 usage 출처). model 은 생성 호출 값
        u = t.get("usage") or {}
        if u:
            usage["prompt_tokens"] = usage.get("prompt_tokens", 0) + u.get("prompt_tokens", 0)
            usage["completion_tokens"] = usage.get("completion_tokens", 0) + u.get("completion_tokens", 0)
            usage.setdefault("model", None)
            if not usage.get("model"):
                usage["model"] = u.get("model")
    if usage.get("model"):
        done["usage"] = {"model": usage["model"], "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                         "completion_tokens": int(usage.get("completion_tokens", 0))}
    emit(done)
    return Command(goto=END, update={"trace": [{"node": "responder"}]})


clarify.__annotations__["return"] = Command[Literal["responder"]]
out_of_scope.__annotations__["return"] = Command[Literal["responder"]]
responder.__annotations__["return"] = Command[Literal["__end__"]]
