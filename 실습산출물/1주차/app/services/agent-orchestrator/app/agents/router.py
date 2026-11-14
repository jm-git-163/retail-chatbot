"""router — 규칙 선처리 → chat-small 분류(JSON) → 라우팅(설계서 §4 R-0~R-5).

router 실패(8초 초과·JSON 파싱 실패)는 라우팅하지 않고 LLMUnavailable 을 던진다 → API 계층이 error LLM_UNAVAILABLE 로 끝낸다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from .. import spec
from ..context import LLMUnavailable, ctx_of
from ..llm import log_model_call, model_name_of, usage_of
from ..logging_setup import log
from .prompts import ROUTER_SYSTEM
from .workers import emit

logger = logging.getLogger("agent.router")

# R-0 규칙 선처리(FR-17·AC-FR17-1·3): 실행·실시간 조회·본인 개인정보 조회 요청. 정책 질문("반품할 수 있어?")은 걸리지 않게 '실행' 표현만 잡는다.
OOS_RULES: list[tuple[str, re.Pattern]] = [
    ("payment", re.compile(r"결제\s*(해|하고|진행|취소|좀)|환불\s*(해\s*줘|해\s*주세요|해주세요|처리|진행|신청|받고\s*싶)")),
    ("order", re.compile(r"주문\s*(을|좀)?\s*(취소|변경|수정|넣어|해\s*줘|해주세요)|주문\s*(해\s*줘|해주세요)")),
    ("return", re.compile(r"(반품|교환)\s*(을|좀)?\s*(접수|신청|해\s*줘|해주세요|처리|진행)")),
    ("stock", re.compile(r"재고\s*(가|는)?\s*(있|남아|몇|확인|조회)|실시간\s*재고")),
    ("delivery", re.compile(r"배송\s*(이|은)?\s*(어디|위치|조회|추적|언제\s*(와|도착))|택배\s*(어디|위치|조회)|송장")),
    ("personal", re.compile(r"(내|제)\s*(주소|주문\s*내역|개인\s*정보|전화\s*번호|이메일|카드)\s*(알려|조회|확인|뭐|보여)")),
]
DEICTIC_RE = re.compile(r"(이|그|저)\s*(거|것|걸|게|상품|제품|셔츠|바지|옷|니트|가디건|원피스|러그|이불|침구)")
INTENTS = ("S1", "S2", "S3", "S4")
ENTITY_KEYS = ("product_ids", "product_names", "category_name", "material", "color", "min_price", "max_price", "promotion_ids")


def rule_oos(text: str) -> str | None:
    for reason, rx in OOS_RULES:
        if rx.search(text):
            return reason
    return None


def parse_classification(raw: str) -> dict:
    """chat-small 출력에서 JSON 객체 하나를 읽는다. 형식이 틀리면 ValueError."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        raise ValueError("JSON 없음")
    data = json.loads(m.group(0))
    intent = data.get("intent")
    if intent not in INTENTS:
        raise ValueError(f"intent 값 {intent!r}")
    conf = float(data.get("confidence", 0))
    ents_in = data.get("entities") or {}
    ents: dict[str, Any] = {}
    for k in ENTITY_KEYS:
        v = ents_in.get(k) if isinstance(ents_in, dict) else None
        if k in ("product_ids", "product_names", "promotion_ids"):
            ents[k] = [str(x) for x in v] if isinstance(v, list) else []
        elif k in ("min_price", "max_price"):
            ents[k] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None
        else:
            ents[k] = str(v) if isinstance(v, str) and v else None
    return {"intent": intent, "confidence": conf, "entities": ents}


def deictic_candidates(message: str, history: list[dict]) -> list[str] | None:
    """지시어가 있으면 가장 최근 assistant 턴의 product_ids(최대 순서 유지)를 돌려준다. 지시어가 없으면 None."""
    if not DEICTIC_RE.search(message):
        return None
    for turn in reversed(history or []):
        if turn.get("role") == "assistant" and turn.get("product_ids"):
            return list(dict.fromkeys(turn["product_ids"]))
    return []


async def router(state: dict, config: RunnableConfig) -> Any:
    ctx = ctx_of(config)
    nd = spec.node("router")
    lim = spec.limits()
    routes = spec.graph_spec()["routes"]
    t_node = time.perf_counter()
    emit({"type": "agent", "node": nd["event_node"], "status": "start"})
    req = state["request"]
    msg = req["message"]
    tokens = 0
    if req.get("pii_masked"):                      # AC-FR17-2: 첫 token 으로 입력 금지 안내
        emit({"type": "token", "seq": 0, "text": "개인정보는 입력하지 마세요. "})
        tokens = 1

    entities: dict[str, Any] = {}
    usage: dict = {}
    classified: str | None = None
    confidence = None
    oos = rule_oos(msg)
    if oos:                                        # R-0
        intent = "out_of_scope"
        entities["oos_reason"] = oos
    else:
        alias = ctx.settings.chat_small_alias
        timeout = min(float(nd["timeout_s"]), ctx.remaining())
        t0 = time.perf_counter()
        hist = "\n".join(f"{h.get('role')}: {h.get('content', '')[:200]}" for h in (req.get("history") or [])[-lim["history_turns"]:])
        user = (f"최근 대화:\n{hist}\n\n" if hist else "") + f"질문: {msg}\n사용자 유형: {req.get('user_type')}"
        try:
            model = ctx.model("router", alias, timeout)
            res = await asyncio.wait_for(model.ainvoke([{"role": "system", "content": ROUTER_SYSTEM},
                                                        {"role": "user", "content": user}]), timeout=max(0.05, timeout))
            usage = {**usage_of(res), "model": model_name_of(res) or alias}
            parsed = parse_classification(res.content if isinstance(res.content, str) else str(res.content))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — 8초 초과·연결 실패·JSON 파싱 실패
            log_model_call(alias, "router", t0, usage, f"error:{type(e).__name__}")
            raise LLMUnavailable(f"router 분류 실패({type(e).__name__})") from None
        log_model_call(alias, "router", t0, usage, "ok")
        classified, confidence = parsed["intent"], parsed["confidence"]
        entities = parsed["entities"]
        cands = deictic_candidates(msg, req.get("history") or [])
        if classified == "S4" and req.get("user_type") == "customer":      # R-1 AC-FR19-2
            intent = "out_of_scope"
            entities["oos_reason"] = "customer_s4"
        elif cands is not None and len(cands) >= 2:                          # R-2 AC-FR20-2
            intent = "clarify"
            entities["candidates"] = cands
        elif confidence < lim["router_confidence_min"]:                      # R-3
            intent = "clarify"
            entities["candidates"] = []
        else:
            if cands is not None and len(cands) == 1:                        # R-4 AC-FR20-1
                entities["product_ids"] = list(dict.fromkeys(cands + entities.get("product_ids", [])))
            intent = classified                                              # R-5
    ev_intent = spec.event_intent(intent, classified)
    if ev_intent is None:                          # R-0 은 분류값이 없다 — out_of_scope 로 매핑되므로 여기 오지 않음
        ev_intent = "out_of_scope"
    end = {"type": "agent", "node": nd["event_node"], "status": "end", "intent": ev_intent}
    emit(end)
    # AC-FR12-3: 분류 결과(의도·에이전트)를 요청 ID 와 함께 로그에
    log(logger, logging.INFO, "route", intent=intent, classified_intent=classified, confidence=confidence,
        agent=routes[intent], rule="R-0" if oos else None)
    return Command(goto=routes[intent], update={
        "intent": intent, "classified_intent": classified or "", "entities": entities, "scenario": routes[intent],
        "loop_count": 0, "variant_retries": {},
        "trace": [{"node": "router", "pass": 0, "ms": int((time.perf_counter() - t_node) * 1000),
                   "alias": ctx.settings.chat_small_alias, "tokens": tokens, "tool_calls": 0, "outcome": intent,
                   "usage": usage}]})


router.__annotations__["return"] = Command[Literal[tuple(spec.node("router")["next"])]]  # type: ignore[misc]
