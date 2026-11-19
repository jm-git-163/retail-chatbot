"""테스트 대역 — 네트워크 없음.

- ScriptedChat: langchain-core 공식 GenericFakeChatModel 을 상속한 가짜 ChatModel. 역할(router·search·gen)마다 공유 대본(list)을
  앞에서부터 꺼낸다. 대본 원소: str | AIMessage(tool_calls 포함 가능) | Step(advance·raise·interrupt·model_name·fn).
  bind_tools 는 자기 자신을 돌려준다(create_agent 가 툴을 바인딩할 수 있게, 설계 증적 probe 와 같은 방식).
  스트림은 공백 단위 청크(GenericFakeChatModel 과 같은 분할)이고, 첫 청크에 response_metadata.model_name, 마지막 청크에 usage_metadata 를 싣는다.
- FakeClock: 예산 계산용 단조 시계. 대본 Step(advance=…) 이 모델 호출 중에 시계를 움직여 "느린 모델"을 흉내 낸다.
- catalog/retrieval 가짜: httpx.MockTransport 핸들러(경로별 응답, 장애 주입).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterator

import httpx
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from app.config import Settings
from app.context import KST, Deps

NOW = datetime(2026, 11, 14, 12, 0, 0, tzinfo=KST)


@dataclass
class Step:
    msg: Any = None                      # str | AIMessage
    fn: Callable[[list], Any] | None = None   # 프롬프트(messages)를 보고 응답을 만든다
    advance: float = 0.0                 # 호출 중 시계를 이만큼 움직인다
    raise_exc: BaseException | None = None    # 첫 청크 전에 실패
    interrupt: bool = False              # 첫 청크를 보낸 뒤 실패
    model_name: str | None = None
    usage: tuple[int, int] = (11, 7)


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


class ScriptedChat(GenericFakeChatModel):
    role: str = "gen"
    script: Any = None
    clock: Any = None
    seen: Any = None

    def bind_tools(self, tools, **kw):   # create_agent 가 부른다
        return self

    def _next(self, messages) -> tuple[AIMessage, Step]:
        if not self.script:
            raise RuntimeError(f"대본 소진: {self.role}")
        item = self.script.pop(0)
        st = item if isinstance(item, Step) else Step(msg=item)
        self.seen.append({"role": self.role, "messages": messages})
        if st.advance and self.clock is not None:
            self.clock.advance(st.advance)
        if st.raise_exc is not None:
            raise st.raise_exc
        m = st.fn(messages) if st.fn else st.msg
        m = AIMessage(content=m) if isinstance(m, str) else m
        return m, st

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        m, st = self._next(messages)
        m = m.model_copy(update={"usage_metadata": {"input_tokens": st.usage[0], "output_tokens": st.usage[1],
                                                    "total_tokens": sum(st.usage)},
                                 "response_metadata": {"model_name": st.model_name or "fake-small"}})
        return ChatResult(generations=[ChatGeneration(message=m)])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        m, st = self._next(messages)
        parts = [p for p in re.split(r"(\s)", m.content) if p]
        for i, p in enumerate(parts):
            md = {"model_name": st.model_name or "fake-large"} if i == 0 else {}
            um = ({"input_tokens": st.usage[0], "output_tokens": st.usage[1], "total_tokens": sum(st.usage)}
                  if i == len(parts) - 1 else None)
            ch = ChatGenerationChunk(message=AIMessageChunk(content=p, response_metadata=md, usage_metadata=um))
            if run_manager:
                run_manager.on_llm_new_token(p, chunk=ch)
            yield ch
            if st.interrupt and i == 0:
                raise ConnectionError("stream cut")


@dataclass
class FakeLLMs:
    router: list = field(default_factory=list)
    search: list = field(default_factory=list)
    gen: list = field(default_factory=list)
    clock: FakeClock = field(default_factory=FakeClock)
    seen: list = field(default_factory=list)
    made: list = field(default_factory=list)

    def factory(self, *, role: str, alias: str, timeout: float, request_id: str):
        self.made.append({"role": role, "alias": alias, "timeout": timeout, "request_id": request_id})
        return ScriptedChat(messages=iter([]), role=role, script=getattr(self, role), clock=self.clock, seen=self.seen)


def router_json(intent: str, confidence: float = 0.9, **entities) -> str:
    return json.dumps({"intent": intent, "confidence": confidence, "entities": entities}, ensure_ascii=False)


def tool_turn(*calls: tuple[str, dict], i: int = 0) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": n, "args": a, "id": f"call-{i}-{k}", "type": "tool_call"}
                                             for k, (n, a) in enumerate(calls)])


DONE_TURN = "완료"


def ref(messages: list, title: str) -> str:
    """생성 프롬프트의 <근거 k> 중 제목이 title 인 블록 번호 → "[k]" (가짜 모델이 근거 번호를 고르는 방법)."""
    user = messages[-1].content if hasattr(messages[-1], "content") else messages[-1]["content"]
    for k, body in re.findall(r"<근거 (\d+)>\n(.*?)\n</근거 \1>", user, re.S):
        if f'"제목": "{title}"' in body:
            return f"[{k}]"
    return "[99]"


# ---------------------------------------------------------------------------- catalog·retrieval 가짜
PRODUCTS = {
    "P-1023": {"id": "P-1023", "name": "린넨 레귤러 셔츠", "description": "통기성 좋은 린넨 셔츠", "price": 45000,
               "category_id": "C-SHIRT", "brand_id": "B-LINO", "material": "린넨 100%", "colors": ["화이트"],
               "tags": ["출근", "여름"], "image_url": "/images/products/P-1023.jpg"},
    "P-1021": {"id": "P-1021", "name": "린넨 레귤러 반팔 셔츠", "price": 32000, "category_id": "C-SHIRT", "material": "린넨 100%"},
    "P-1003": {"id": "P-1003", "name": "린넨 반팔 셔츠", "price": 36000, "category_id": "C-SHIRT", "material": "린넨 100%"},
}
PROMOS = {
    "PR-2026-11D": {"id": "PR-2026-11D", "name": "린넨 셔츠 앙코르", "discount_type": "percent", "discount_value": 10,
                    "starts_on": "2026-11-01", "ends_on": "2026-11-30", "channel": "online", "stackable": True,
                    "product_ids": ["P-1023"]},
    "PR-2026-07": {"id": "PR-2026-07", "name": "여름 린넨 세일", "discount_type": "percent", "discount_value": 20,
                   "starts_on": "2026-07-01", "ends_on": "2026-08-31", "channel": "all", "stackable": False,
                   "category_ids": ["C-SHIRT"]},
}
CATEGORIES = [{"id": "C-SHIRT", "name": "셔츠", "group_name": "의류", "parent_id": None},
              {"id": "C-PANTS", "name": "바지", "group_name": "의류", "parent_id": None}]
POLICY_HIT = {"doc_id": "POL-OMNI", "chunk_id": "POL-OMNI#제1조", "title": "온라인 구매 상품의 매장 반품·교환",
              "snippet": "받은 날부터 7일 이내에 전국 모아리빙 매장에서 반품할 수 있다", "score": 0.0325, "bm25_rank": 1,
              "vector_rank": 2, "source": "모아리빙 고객센터 정책(합성) 제1조", "doc_type": "policy"}
BRAND_HIT = {"doc_id": "BG-TONE", "chunk_id": "BG-TONE#forbidden", "title": "모아리빙 브랜드 톤 가이드",
             "snippet": "금지 표현: 최저가, 무조건, 100% 만족, 역대급, 파격, 완판 임박, 단 하루", "score": 0.03,
             "bm25_rank": 1, "vector_rank": 1, "source": "모아리빙 마케팅팀(합성)", "doc_type": "brand_guide"}
GRAPH_FACTS = [
    {"subject": "P-1023", "relation": "APPLIES_TO", "object": "PR-2026-11D",
     "path": ["(Promotion PR-2026-11D)", "-[:APPLIES_TO]->", "(Product P-1023)"],
     "properties": {"status": "active", "starts_on": "2026-11-01", "ends_on": "2026-11-30", "channel": "online", "stackable": True}},
    {"subject": "P-1023", "relation": "APPLIES_TO", "object": "PR-2026-07",
     "path": ["(Promotion PR-2026-07)", "-[:APPLIES_TO]->", "(Category 셔츠)", "<-[:IN_CATEGORY]-", "(Product P-1023)"],
     "properties": {"status": "ended", "starts_on": "2026-07-01", "ends_on": "2026-08-31", "channel": "all", "stackable": False}},
]


class Upstream:
    """httpx.MockTransport 핸들러. faults: 경로 접두사 → 'timeout' | 'connect' | 503 | 500 | 400 | 'contract'."""

    def __init__(self, faults: dict | None = None, products_empty: bool = False, policy_hits: list | None = None,
                 health: dict | None = None):
        self.faults = faults or {}
        self.products_empty = products_empty
        self.policy_hits = policy_hits if policy_hits is not None else [POLICY_HIT]
        self.health = health or {}
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.method, path, {"params": dict(request.url.params), "body": body,
                                                  "rid": request.headers.get("X-Request-Id")}))
        for prefix, kind in self.faults.items():
            if path.startswith(prefix):
                if kind == "timeout":
                    raise httpx.ReadTimeout("timeout", request=request)
                if kind == "connect":
                    raise httpx.ConnectError("refused", request=request)
                if kind == "contract":
                    return httpx.Response(200, json={"unexpected": True})
                return httpx.Response(int(kind), json={"code": "X", "message": f"fault {kind}"})
        if path in self.health:
            return httpx.Response(self.health[path], json={"status": "ok"})
        if path in ("/health/liveliness", "/healthz", "/actuator/health/readiness"):
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/catalog/categories":
            return httpx.Response(200, json=CATEGORIES)
        if path == "/api/catalog/products":
            items = [] if self.products_empty else [PRODUCTS[k] for k in ("P-1023", "P-1021", "P-1003")]
            return httpx.Response(200, json={"items": items, "page": 0, "size": 20, "total": len(items)})
        if path.startswith("/api/catalog/products/"):
            p = PRODUCTS.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=p) if p else httpx.Response(404, json={"code": "NOT_FOUND", "message": "없음"})
        if path == "/api/catalog/promotions":
            items = [PROMOS["PR-2026-11D"]]
            return httpx.Response(200, json={"items": items, "page": 0, "size": 20, "total": len(items)})
        if path.startswith("/api/catalog/promotions/"):
            p = PROMOS.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=p) if p else httpx.Response(404, json={"code": "NOT_FOUND", "message": "없음"})
        if path == "/search/hybrid":
            dt = (body.get("filters") or {}).get("doc_type")
            hits = {"policy": self.policy_hits, "faq": [], "brand_guide": [BRAND_HIT]}.get(dt, self.policy_hits)
            return httpx.Response(200, json={"hits": hits, "degraded": False})
        if path == "/search/graph":
            return httpx.Response(200, json={"entities": [{"name": "린넨 레귤러 셔츠", "label": "Product", "id": "P-1023"}],
                                             "template": "product_promotions", "facts": GRAPH_FACTS})
        return httpx.Response(404, json={"code": "NOT_FOUND", "message": path})

    def count(self, prefix: str) -> int:
        return sum(1 for _m, p, _ in self.calls if p.startswith(prefix))


SETTINGS = Settings(ai_gateway_url="http://gw.test", litellm_master_key="sk-test-secret-value",
                    retrieval_url="http://retrieval.test", catalog_url="http://catalog.test")


def make_deps(llms: FakeLLMs, upstream: Upstream) -> Deps:
    return Deps(settings=SETTINGS, model_factory=llms.factory,
                http=httpx.AsyncClient(transport=httpx.MockTransport(upstream)), clock=llms.clock, wall=lambda: NOW)
