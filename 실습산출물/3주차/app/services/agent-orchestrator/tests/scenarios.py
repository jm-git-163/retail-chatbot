"""설계 시나리오 14개(graph_spec scenarios)의 가짜 LLM 대본·가짜 업스트림 — 실제 그래프 노드가 판정한다(스텁 아님)."""
from __future__ import annotations

from langgraph.errors import GraphRecursionError  # noqa: F401  (문서용)

from .conftest import request
from .fakes import DONE_TURN, FakeLLMs, Step, Upstream, ref, router_json, tool_turn

S1_Q = "여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘"
S1_ENT = {"category_name": "셔츠", "material": "린넨", "max_price": 50000}
S1_SEARCH = [tool_turn(("get_categories", {"name": "셔츠"}), i=0),
             tool_turn(("get_products", {"category_id": "C-SHIRT", "material": "린넨", "max_price": 50000}), i=1),
             DONE_TURN]


def g(*sentences):
    """생성 대본: 각 원소 (상품 제목, 문장 템플릿{r}) → [k] 를 프롬프트에서 찾아 붙인다."""
    def fn(messages):
        return " ".join(t.format(r=ref(messages, title)) for title, t in sentences)
    return Step(fn=fn)


OK1 = ("린넨 레귤러 셔츠", "린넨 레귤러 셔츠는 45,000원이에요 {r}.")
OK2 = ("린넨 레귤러 반팔 셔츠", "린넨 레귤러 반팔 셔츠는 32,000원이에요 {r}.")
BAD_ID = ("린넨 레귤러 반팔 셔츠", "P-9999 린넨 스페셜 셔츠도 좋아요 {r}.")       # C-1
BAD_PRICE = ("린넨 레귤러 반팔 셔츠", "린넨 레귤러 반팔 셔츠는 39,000원이에요 {r}.")  # C-2


def build(sid: str):
    """반환 (llms, upstream, request, patch) — patch: graph_spec 경로 → 값(시나리오가 요구하는 변형)."""
    llms, up, patch = FakeLLMs(), Upstream(), {}
    if sid == "S1":
        llms.router = [router_json("S1", **S1_ENT)]
        llms.search = list(S1_SEARCH)
        llms.gen = [g(OK1, OK2)]
        req = request(S1_Q)
    elif sid == "S1-partial":
        llms.router = [router_json("S1", **S1_ENT)]
        llms.search = list(S1_SEARCH)
        llms.gen = [g(OK1, BAD_ID), g(OK2)]
        req = request(S1_Q)
    elif sid == "S1-retry":
        llms.router = [router_json("S1", **S1_ENT)]
        llms.search = list(S1_SEARCH)
        llms.gen = [g(("린넨 레귤러 셔츠", "P-9999 셔츠를 추천해요 {r}.")), g(OK1)]
        req = request(S1_Q)
    elif sid == "S1-limit":
        llms.router = [router_json("S1", **S1_ENT)]
        llms.search = list(S1_SEARCH)
        llms.gen = [g(OK1, BAD_PRICE), g(BAD_PRICE), g(BAD_PRICE), g(BAD_PRICE)]
        req = request(S1_Q)
    elif sid == "S1-empty":
        up = Upstream(products_empty=True)
        llms.router = [router_json("S1", **S1_ENT)]
        llms.search = [tool_turn(("get_categories", {"name": "셔츠"}), i=0),
                       tool_turn(("get_products", {"category_id": "C-SHIRT", "material": "린넨", "max_price": 50000}), i=1),
                       tool_turn(("get_products", {"category_id": "C-SHIRT", "material": "린넨", "max_price": 60000}), i=2),
                       DONE_TURN]
        req = request(S1_Q)
    elif sid == "S1-searchfail":
        # 검색 단계 GraphRecursionError(툴 결과 0): 하위 그래프 recursion_limit 을 1로 낮춰 실제 GraphRecursionError 를 낸다.
        # router 가 60초 걸려(가짜 시계) critic 시점 남은 예산 30초 → 재검색 예산(≥ 40초) 없음
        patch[("nodes", "product_agent", "search_recursion_limit")] = 1
        llms.router = [Step(msg=router_json("S1", **S1_ENT), advance=60)]
        llms.search = list(S1_SEARCH)
        req = request(S1_Q)
    elif sid == "S2":
        llms.router = [router_json("S2", product_names=["린넨 레귤러 셔츠"])]
        llms.search = [tool_turn(("search_graph", {"query": "린넨 레귤러 셔츠 할인"}), i=0),
                       tool_turn(("get_promotions", {"ids": ["PR-2026-11D", "PR-2026-07"]}),
                                 ("get_products", {"ids": ["P-1023"]}), i=1),
                       DONE_TURN]
        llms.gen = [Step(fn=lambda m: (f"린넨 셔츠 앙코르는 11월 30일까지 온라인에서 10% 할인돼요 {ref(m, '린넨 셔츠 앙코르')}"
                                       f"{ref(m, 'P-1023 APPLIES_TO PR-2026-11D (active)')}. "
                                       f"여름 린넨 세일 20% 할인은 8월 31일에 종료된 프로모션이에요 {ref(m, '여름 린넨 세일')}"
                                       f"{ref(m, 'P-1023 APPLIES_TO PR-2026-07 (ended)')}."))]
        req = request("린넨 레귤러 셔츠에 적용되는 할인 있어?")
    elif sid == "S3":
        llms.router = [router_json("S3")]
        llms.search = [tool_turn(("search_hybrid", {"query": "온라인 구매 매장 반품", "filters": {"doc_type": "policy"}}), i=0),
                       DONE_TURN]
        llms.gen = [g(("온라인 구매 상품의 매장 반품·교환", "온라인에서 산 상품은 받은 날부터 7일 이내에 전국 매장에서 반품할 수 있어요 {r}."))]
        req = request("온라인에서 산 걸 매장에서 반품할 수 있어?")
    elif sid == "S3-noevidence":
        low = {"doc_id": "POL-RETURN", "chunk_id": "POL-RETURN#제3조", "title": "반품 기한", "snippet": "반품은 7일 이내",
               "score": 0.01, "bm25_rank": 9, "vector_rank": None, "source": "정책 제3조", "doc_type": "policy"}
        up = Upstream(policy_hits=[low])
        llms.router = [router_json("S3")]
        llms.search = [tool_turn(("search_hybrid", {"query": "해외 직구 반품", "filters": {"doc_type": "policy"}}), i=0),
                       DONE_TURN]
        llms.gen = []                       # 생성하지 않아야 한다(호출되면 대본 소진 오류)
        req = request("해외 직구 상품 반품 규정 알려 줘")
    elif sid in ("S4", "S4-budget"):
        llms.router = [router_json("S4", product_ids=["P-1023"])]
        llms.search = [tool_turn(("get_products", {"ids": ["P-1023"]}), ("get_promotions", {"product_id": "P-1023"}),
                                 ("search_hybrid", {"query": "브랜드 톤 금지 표현", "filters": {"doc_type": "brand_guide"}}), i=0),
                       DONE_TURN]
        v1 = g(("린넨 레귤러 셔츠", "린넨 레귤러 셔츠, 바람이 통하는 여름 출근룩 {r}"))
        v2_ok = g(("린넨 셔츠 앙코르", "린넨 셔츠 앙코르 10% 할인, 11월 30일까지 온라인에서 {r}"))
        if sid == "S4":
            v2_bad = g(("린넨 셔츠 앙코르", "린넨 셔츠 앙코르 20% 할인 {r}"))
            v3_bad = g(("린넨 레귤러 셔츠", "린넨 레귤러 셔츠 39,000원 {r}"))
            llms.gen = [v1, v2_bad, v3_bad, v2_ok, v3_bad, v3_bad]
        else:
            v2_slow = g(("린넨 셔츠 앙코르", "린넨 셔츠 앙코르 10% 할인, 11월 30일까지 온라인에서 {r}"))
            v2_slow.advance = 70             # 안 2 생성 중 70초 → 안 3 시작 전 남은 예산 20초 < 25초
            llms.gen = [v1, v2_slow]
        req = request("P-1023 린넨 셔츠, 앙코르 할인 넣어서 인스타 캡션 3개", user_type="marketer", channel="instagram")
    elif sid == "S4-customer":
        llms.router = [router_json("S4", product_ids=["P-1023"])]
        req = request("P-1023 린넨 셔츠 인스타 캡션 3개 써 줘", user_type="customer")
    elif sid == "OOS":
        llms.router = []                    # R-0 규칙 선처리 — 모델을 부르지 않는다
        req = request("어제 주문한 거 주문 취소해 줘")
    elif sid == "CLARIFY":
        llms.router = [router_json("S2")]
        req = request("이 셔츠에 적용되는 할인 있어?",
                      history=[{"role": "assistant", "content": "린넨 레귤러 셔츠와 와이드 슬랙스를 추천드려요.",
                                "product_ids": ["P-1023", "P-2001"]}])
    else:
        raise KeyError(sid)
    return llms, up, req, patch
