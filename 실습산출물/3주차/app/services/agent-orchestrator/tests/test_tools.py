"""툴 계층(httpx MockTransport) — x-api-mapping·x-http-mapping·error.schema 정규화·재시도·5초 타임아웃·계약 오류,
그리고 툴 오류·한도 초과가 그래프에서 '근거 없이 진행 → C-5 → 확인 필요'가 되는지."""
from __future__ import annotations

import asyncio

import httpx
import pytest
from jsonschema import Draft202012Validator

from app import spec
from app.context import new_ctx
from app.tools.http_tools import ToolClient

from .conftest import run_graph
from .fakes import DONE_TURN, FakeLLMs, Upstream, make_deps, tool_turn
from .scenarios import S1_ENT, S1_Q, S1_SEARCH, build
from .fakes import router_json

ERR = Draft202012Validator(spec.error_schema())


def call(up: Upstream, name: str, args: dict, llms: FakeLLMs | None = None):
    llms = llms or FakeLLMs()
    deps = make_deps(llms, up)

    async def go():
        ctx = new_ctx(deps, "rid-tool", 90)
        tc = ToolClient(ctx, stage_deadline=ctx.started + 15)
        out = await tc.call(name, args)
        await deps.http.aclose()
        return out, tc
    return asyncio.run(go())


def test_products_query_param_mapping_and_omitted_fields():
    up = Upstream()
    out, _ = call(up, "get_products", {"category_id": "C-SHIRT", "material": "린넨", "color": "화이트",
                                       "min_price": 10000, "max_price": 50000, "size": 5, "q": "셔츠"})
    _m, path, info = up.calls[0]
    assert path == "/api/catalog/products"
    assert info["params"] == {"categoryId": "C-SHIRT", "material": "린넨", "color": "화이트", "minPrice": "10000",
                              "maxPrice": "50000", "size": "5", "q": "셔츠"}
    assert info["rid"] == "rid-tool"                       # X-Request-Id 전파
    assert set(out) == {"items", "total"}                  # page·size 는 x-omitted


def test_products_ids_path_and_missing_ids():
    up = Upstream()
    out, _ = call(up, "get_products", {"ids": ["P-1023", "P-9999"]})
    assert [p for _m, p, _ in up.calls] == ["/api/catalog/products/P-1023", "/api/catalog/products/P-9999"]
    assert [i["id"] for i in out["items"]] == ["P-1023"] and out["missing_ids"] == ["P-9999"]


def test_promotions_active_filled_by_tool_and_activeAt_mapping():
    up = Upstream()
    out, _ = call(up, "get_promotions", {"ids": ["PR-2026-11D", "PR-2026-07"]})
    assert {i["id"]: i["active"] for i in out["items"]} == {"PR-2026-11D": True, "PR-2026-07": False}
    up2 = Upstream()
    call(up2, "get_promotions", {"product_id": "P-1023", "at": "2026-11-14T10:00:00+09:00", "channel": "online"})
    assert up2.calls[0][2]["params"] == {"productId": "P-1023", "activeAt": "2026-11-14T10:00:00+09:00", "channel": "online"}


def test_search_body_mapping_and_graph_default_at():
    up = Upstream()
    call(up, "search_hybrid", {"query": "반품", "top_k": 3, "filters": {"doc_type": "policy"}})
    assert up.calls[0][2]["body"] == {"query": "반품", "top_k": 3, "filters": {"doc_type": "policy"}}
    up2 = Upstream()
    call(up2, "search_graph", {"query": "린넨 셔츠 할인"})
    assert up2.calls[0][2]["body"] == {"query": "린넨 셔츠 할인", "at": "2026-11-14T12:00:00+09:00"}


def test_categories_cached_and_filtered():
    up = Upstream()
    out, _ = call(up, "get_categories", {"name": "셔츠"})
    out2, _ = call(up, "get_categories", {"name": "바지"})
    assert out["items"] == [{"id": "C-SHIRT", "name": "셔츠", "parent_id": None}] and out2["items"][0]["id"] == "C-PANTS"
    assert up.count("/api/catalog/categories") == 1


@pytest.mark.parametrize("fault,code,retryable,http_status,calls", [
    ("timeout", "TIMEOUT", True, None, 2),
    ("connect", "UPSTREAM_ERROR", True, None, 2),
    (503, "UPSTREAM_ERROR", True, 503, 2),
    (500, "UPSTREAM_ERROR", True, 500, 2),
    (400, "BAD_INPUT", False, 400, 1),          # 같은 입력 재시도 안 함
    ("contract", "UPSTREAM_ERROR", True, 200, 2),
])
def test_http_error_mapping_and_retry(fault, code, retryable, http_status, calls):
    up = Upstream(faults={"/search/hybrid": fault})
    out, tc = call(up, "search_hybrid", {"query": "반품"})
    assert list(ERR.iter_errors(out)) == []                # error.schema.json 형식
    e = out["error"]
    assert (e["code"], e["retryable"], e["http_status"], e["upstream"], e["request_id"]) == \
           (code, retryable, http_status, "retrieval-service", "rid-tool")
    assert up.count("/search/hybrid") == calls             # retryable 은 1회 재시도(tool_retry_max)
    assert tc.calls[-1]["retries"] == calls - 1


def test_404_on_non_ids_path_is_not_found():
    up = Upstream(faults={"/api/catalog/categories": 404})
    out, _ = call(up, "get_categories", {})
    assert out["error"]["code"] == "NOT_FOUND" and out["error"]["retryable"] is False


def test_input_schema_violation_is_bad_input_without_upstream_call():
    up = Upstream()
    out, _ = call(up, "get_products", {"category_id": "셔츠"})       # 패턴 ^C-[A-Z]+$ 위반
    assert out["error"]["code"] == "BAD_INPUT" and up.calls == []


def test_tool_timeout_is_5s_or_stage_remaining(monkeypatch):
    seen = []

    class Rec(httpx.AsyncClient):
        async def request(self, *a, **kw):
            seen.append(kw["timeout"])
            return await super().request(*a, **kw)
    up, llms = Upstream(), FakeLLMs()
    deps = make_deps(llms, up)
    deps.http = Rec(transport=httpx.MockTransport(up))

    async def go():
        ctx = new_ctx(deps, "r", 90)
        await ToolClient(ctx, stage_deadline=ctx.started + 15).call("search_hybrid", {"query": "x"})
        await ToolClient(ctx, stage_deadline=ctx.started + 2).call("search_hybrid", {"query": "x"})
        await deps.http.aclose()
    asyncio.run(go())
    assert seen[0] == spec.limits()["tool_timeout_s"] == 5 and seen[1] == pytest.approx(2.0)


# ------------------------------------------------------------------ 그래프 수준: 툴 오류 → 근거 없이 진행 → C-5 → 확인 필요
@pytest.mark.parametrize("fault", ["timeout", 503, "contract"])
def test_tool_failure_leads_to_needs_check(fault):
    llms, _up, req, _ = build("S1")
    up = Upstream(faults={"/api/catalog/products": fault})
    llms.gen = []                                          # 근거 0 → 생성 단계를 부르지 않는다
    r = run_graph(llms, up, req)
    done = r["events"][-1]
    assert done["type"] == "done" and done["needs_check"] is True and done["citations"] == []
    t = [t for t in r["trace"] if t["node"] == "product_agent"]
    assert t[0]["held"] == ["C-5"]
    assert any(x["tool"] == "get_products" for x in t[0]["tool_errors"])
    assert "확인할 수 없습니다" in [e for e in r["events"] if e["type"] == "token"][-1]["text"]


def test_tool_call_limit_exceeded_stops_at_n():
    """모델이 tool_call_limit(N=2, faq_agent)보다 2회 더 툴을 부르려 해도 실행된 툴 = N, GraphRecursionError 없음(5N+6)."""
    n = spec.node("faq_agent")["tool_call_limit"]
    llms, up = FakeLLMs(), Upstream()
    llms.router = [router_json("S3")]
    llms.search = [tool_turn(("search_hybrid", {"query": f"반품 {i}", "filters": {"doc_type": "policy"}}), i=i) for i in range(n + 2)] + [DONE_TURN]
    from .scenarios import g
    llms.gen = [g(("온라인 구매 상품의 매장 반품·교환", "받은 날부터 7일 이내에 매장에서 반품할 수 있어요 {r}."))]
    from .conftest import request
    r = run_graph(llms, up, request("온라인에서 산 걸 매장에서 반품할 수 있어?"))
    assert up.count("/search/hybrid") == n
    t = next(t for t in r["trace"] if t["node"] == "faq_agent")
    assert t["outcome"] == "ok" and t["tool_calls"] == n
    assert r["events"][-1]["needs_check"] is False


def test_model_call_limit_ends_search_stage():
    """모델 호출 한도 N+1 에서 검색 단계가 끝나면(end) 남은 대본이 쓰이지 않는다."""
    m = spec.node("faq_agent")["model_call_limit"]
    llms, up = FakeLLMs(), Upstream()
    llms.router = [router_json("S3")]
    llms.search = [tool_turn(("search_hybrid", {"query": f"q{i}"}), i=i) for i in range(m + 3)]
    llms.gen = ["정책 확인 [1]."]
    from .conftest import request
    run_graph(llms, up, request("반품 규정"))
    assert sum(1 for s in llms.seen if s["role"] == "search") == m


def test_s1_baseline_still_passes_with_search_script():
    llms, up = FakeLLMs(), Upstream()
    llms.router = [router_json("S1", **S1_ENT)]
    llms.search = list(S1_SEARCH)
    from .scenarios import OK1, g
    llms.gen = [g(OK1)]
    from .conftest import request
    r = run_graph(llms, up, request(S1_Q))
    assert r["events"][-1]["citations"] == ["P-1023"]
