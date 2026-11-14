"""엔드포인트 — 가짜 ES·Qdrant·Neo4j·임베딩을 주입한 TestClient, 응답을 retrieval.yaml 스키마로 검증."""
import io
import json
import logging
import re

import httpx
import pytest

from retrieval_service.logging_setup import JsonFormatter, request_id_var

Q_HYBRID = "여름 린넨 셔츠 할인"
Q_GRAPH = "린넨 셔츠에 적용되는 프로모션"

C_SHIRT_ROWS = [  # neo4j-queries.cypher category_promotions 반환 열 모양
    {"subject": "C-SHIRT", "relation": "APPLIES_TO", "object": "PR-2026-11D", "scopes": ["product"],
     "paths": [["(Promotion PR-2026-11D)", "-[:APPLIES_TO]->", "(Product P-1004)", "-[:IN_CATEGORY]->", "(Category 셔츠)"],
               ["(Promotion PR-2026-11D)", "-[:APPLIES_TO]->", "(Product P-1023)", "-[:IN_CATEGORY]->", "(Category 셔츠)"]],
     "status": "active", "starts_on": "2026-11-01", "ends_on": "2026-11-30", "channel": "online", "stackable": True},
    {"subject": "C-SHIRT", "relation": "APPLIES_TO", "object": "PR-2026-07", "scopes": ["category"],
     "paths": [["(Promotion PR-2026-07)", "-[:APPLIES_TO]->", "(Category 셔츠)"]],
     "status": "ended", "starts_on": "2026-07-01", "ends_on": "2026-08-31", "channel": "all", "stackable": False},
]


def ingest(client):
    r = client.post("/ingest/seed")
    assert r.status_code == 200, r.text
    return r.json()


# ── healthz ─────────────────────────────────────────────────────────────────────

def test_healthz_ok(client, contract):
    r = client.get("/healthz")
    assert r.status_code == 200
    contract("Health", r.json())
    assert r.json() == {"status": "ok", "elasticsearch": "ok", "qdrant": "ok", "neo4j": "ok"}


def test_healthz_degraded_and_unavailable(client, contract):
    client.deps.vector.fail = ConnectionError("down")
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "degraded" and r.json()["qdrant"] == "error: ConnectionError"
    contract("Health", r.json())
    client.deps.keyword.fail = client.deps.graph.fail = ConnectionError("down")
    r = client.get("/healthz")
    assert r.status_code == 503
    contract("Problem", r.json())


# ── ingest ──────────────────────────────────────────────────────────────────────

def test_ingest_is_idempotent(client, contract):
    d = client.deps
    first = ingest(client)
    contract("IngestResult", first)
    assert first == {"documents": 59, "chunks": 77, "es_indexed": 77, "qdrant_upserted": 77, "graph_merged": 154}
    sizes1 = (len(d.keyword.docs), len(d.vector.points), len(d.graph.nodes), len(d.graph.rels))
    second = ingest(client)
    sizes2 = (len(d.keyword.docs), len(d.vector.points), len(d.graph.nodes), len(d.graph.rels))
    assert second == first
    assert sizes1 == sizes2 == (77, 77, 50, 104)  # 설계서 실측: 노드 50·관계 104
    assert d.keyword.created == 1 and d.vector.created == 1  # 인덱스·컬렉션은 처음 한 번만 만든다
    # DDL 8문장 + ingest_* 7문장을 매번 실행
    names = [n for n, _ in d.graph.calls if isinstance(n, str) and n.startswith("ingest_")]
    assert names.count("ingest_products") == 2
    # 임베딩은 배치(16)로
    assert max(c["n"] for c in d.embedder.calls) == 16 and sum(c["n"] for c in d.embedder.calls) == 154


def test_ingest_conflict_and_failure(client, contract):
    class Busy:
        def locked(self):
            return True

    real = client.app_ref.state.ingest_lock
    client.app_ref.state.ingest_lock = Busy()
    r = client.post("/ingest/seed")
    assert r.status_code == 409 and r.json()["code"] == "INGEST_IN_PROGRESS"
    contract("Problem", r.json())
    client.app_ref.state.ingest_lock = real
    client.deps.embedder.fail = httpx.ConnectError("x")
    r = client.post("/ingest/seed")
    assert r.status_code == 500 and r.json()["code"] == "INGEST_FAILED"
    contract("Problem", r.json())


# ── hybrid ──────────────────────────────────────────────────────────────────────

def test_hybrid_contract_and_rrf_scores(client, contract):
    ingest(client)
    r = client.post("/search/hybrid", json={"query": Q_HYBRID, "top_k": 5})
    assert r.status_code == 200
    body = r.json()
    contract("HybridResponse", body)
    hits = body["hits"]
    assert body["degraded"] is False and len(hits) >= 3
    assert all(h["source"] and h["doc_id"] and h["snippet"] for h in hits)
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)
    for h in hits:  # 응답 점수 = 응답 순위로 다시 계산한 RRF(k=60)
        want = sum(1 / (60 + r) for r in (h["bm25_rank"], h["vector_rank"]) if r is not None)
        assert h["score"] == pytest.approx(want, rel=1e-12)
    assert any(h["bm25_rank"] and h["vector_rank"] for h in hits)
    # 후보 N = 설정 기본 20 을 양쪽에 같게
    assert client.deps.keyword.calls[-1]["size"] == 20 and client.deps.vector.calls[-1]["limit"] == 20


def test_hybrid_source_uses_title_and_clause(client):
    ingest(client)
    r = client.post("/search/hybrid", json={"query": "매장 반품", "top_k": 20, "filters": {"doc_type": "policy"}})
    hits = r.json()["hits"]
    assert hits and all(h["doc_type"] == "policy" for h in hits)
    omni = [h for h in hits if h["chunk_id"] == "POL-OMNI#제1조"]
    assert omni and omni[0]["source"] == "온라인 구매 상품의 매장 반품·교환 제1조" and omni[0]["doc_id"] == "POL-OMNI"


def test_hybrid_filters_and_candidates_reach_both_backends(client):
    ingest(client)
    f = {"doc_type": "product", "tags": ["여름"]}
    r = client.post("/search/hybrid", json={"query": Q_HYBRID, "top_k": 3, "candidates": 7, "filters": f})
    assert r.status_code == 200
    assert client.deps.keyword.calls[-1]["filters"] == f == client.deps.vector.calls[-1]["filters"]
    assert client.deps.keyword.calls[-1]["size"] == 7 and client.deps.vector.calls[-1]["limit"] == 7
    hits = r.json()["hits"]
    assert len(hits) == 3 and all(h["doc_type"] == "product" for h in hits)


@pytest.mark.parametrize("break_what", ["embed", "qdrant", "embed_timeout"])
def test_hybrid_vector_failure_degrades_to_bm25(client, contract, break_what):
    ingest(client)
    d = client.deps
    if break_what == "embed":
        d.embedder.fail = httpx.ConnectError("gateway down")
    elif break_what == "qdrant":
        d.vector.fail = ConnectionError("qdrant down")
    else:
        d.embedder.delay = 3.0  # > search_timeout_s(1.0)
    r = client.post("/search/hybrid", json={"query": Q_HYBRID})
    assert r.status_code == 200
    body = r.json()
    contract("HybridResponse", body)
    assert body["degraded"] is True and len(body["hits"]) >= 3
    assert all(h["vector_rank"] is None and h["bm25_rank"] is not None for h in body["hits"])
    assert [h["bm25_rank"] for h in body["hits"]] == list(range(1, len(body["hits"]) + 1))


def test_hybrid_bm25_failure_is_503(client, contract):
    ingest(client)
    client.deps.keyword.fail = ConnectionError("es down")
    r = client.post("/search/hybrid", json={"query": Q_HYBRID}, headers={"X-Request-Id": "rid-503"})
    assert r.status_code == 503
    contract("Problem", r.json())
    assert r.json()["code"] == "ES_UNAVAILABLE" and r.json()["request_id"] == "rid-503"
    assert "es down" not in r.json()["message"]  # 예외 메시지(접속 정보 가능)는 내보내지 않는다


@pytest.mark.parametrize("payload", [{}, {"query": ""}, {"query": "x", "top_k": 0}, {"query": "x", "top_k": 21},
                                     {"query": "x", "candidates": 101}, {"query": "x", "filters": {"doc_type": "blog"}}])
def test_hybrid_bad_request_is_400_problem(client, contract, payload):
    r = client.post("/search/hybrid", json=payload)
    assert r.status_code == 400
    contract("Problem", r.json())
    assert r.json()["code"] == "BAD_REQUEST"


# ── graph ───────────────────────────────────────────────────────────────────────

def test_graph_contract_and_paths(client, contract):
    client.deps.graph.canned[("category_promotions", "C-SHIRT")] = C_SHIRT_ROWS
    r = client.post("/search/graph", json={"query": Q_GRAPH, "at": "2026-11-14T10:00:00+09:00"})
    assert r.status_code == 200
    body = r.json()
    contract("GraphResponse", body)
    assert body["template"] == "category_promotions"
    assert body["entities"] == [{"name": "셔츠", "label": "Category", "id": "C-SHIRT"}]
    assert len(body["facts"]) == 2 and all(len(f["path"]) >= 1 for f in body["facts"])
    f0 = body["facts"][0]
    assert f0["path"] == C_SHIRT_ROWS[0]["paths"][0] and f0["properties"]["paths"] == C_SHIRT_ROWS[0]["paths"]
    assert f0["properties"]["status"] == "active" and f0["properties"]["scopes"] == ["product"]
    assert "subject" not in f0["properties"] and "paths" in f0["properties"]
    name, params = client.deps.graph.calls[-1]
    assert name == "category_promotions" and params == {"cid": "C-SHIRT", "at": "2026-11-14T10:00:00+09:00"}


def test_graph_default_at_uses_fixed_clock_and_co_purchase_shape(client, contract):
    client.deps.graph.canned[("product_co_purchase", "P-1023")] = [
        {"subject": "P-1023", "relation": "PAIRS_WITH", "object": "P-1006", "name": "와이드 슬랙스", "price": 49000,
         "path": ["(Product P-1023)", "-[:PAIRS_WITH]-", "(Product P-1006)"]}]
    r = client.post("/search/graph", json={"query": "린넨 레귤러 셔츠랑 같이 사면 좋은 거"})
    body = r.json()
    contract("GraphResponse", body)
    assert body["template"] == "product_co_purchase"
    assert body["facts"][0]["path"] == ["(Product P-1023)", "-[:PAIRS_WITH]-", "(Product P-1006)"]
    assert body["facts"][0]["properties"] == {"name": "와이드 슬랙스", "price": 49000}
    assert client.deps.graph.calls[-1][1] == {"pid": "P-1023"}  # at 은 프로모션 템플릿에만
    client.post("/search/graph", json={"query": "린넨 레귤러 셔츠 할인"})
    assert client.deps.graph.calls[-1][1] == {"pid": "P-1023", "at": "2026-11-14T12:00:00+09:00"}  # FIXED_NOW


def test_graph_no_entity_returns_none_without_querying(client, contract):
    r = client.post("/search/graph", json={"query": "오늘 날씨 어때?"})
    assert r.status_code == 200
    contract("GraphResponse", r.json())
    assert r.json() == {"entities": [], "template": "none", "facts": []}
    assert client.deps.graph.calls == []


def test_graph_errors(client, contract):
    r = client.post("/search/graph", json={"query": Q_GRAPH, "at": "2026-11-14T10:00:00"})  # 오프셋 없음
    assert r.status_code == 400 and r.json()["code"] == "BAD_REQUEST"
    r = client.post("/search/graph", json={"query": Q_GRAPH, "at": "not-a-date"})
    assert r.status_code == 400
    client.deps.graph.fail = ConnectionError("neo4j down")
    r = client.post("/search/graph", json={"query": Q_GRAPH})
    assert r.status_code == 503 and r.json()["code"] == "NEO4J_UNAVAILABLE"
    contract("Problem", r.json())


def test_warmup_runs_all_templates_and_swallows_errors(deps):
    import asyncio

    from retrieval_service.service import warmup

    out = asyncio.run(warmup(deps))
    assert out == {"product_promotions": "ok", "category_promotions": "ok", "product_co_purchase": "ok",
                   "brand_stores": "ok", "elasticsearch": "ok"}
    assert [n for n, _ in deps.graph.calls] == ["product_promotions", "category_promotions", "product_co_purchase", "brand_stores"]
    deps.graph.fail = ConnectionError("x")
    deps.keyword.fail = ConnectionError("x")
    out = asyncio.run(warmup(deps))
    assert set(out.values()) == {"error: ConnectionError"}


# ── 요청 ID·로그·비밀 ────────────────────────────────────────────────────────────

class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


def test_request_id_propagates_to_logs_backends_and_response(client):
    cap = _Capture()
    lg = logging.getLogger("retrieval_service")
    lg.addHandler(cap)
    lg.setLevel(logging.INFO)
    try:
        ingest(client)
        r = client.post("/search/hybrid", json={"query": Q_HYBRID}, headers={"X-Request-Id": "rid-abc"})
    finally:
        lg.removeHandler(cap)
    assert r.headers["X-Request-Id"] == "rid-abc"
    assert client.deps.embedder.calls[-1]["request_id"] == "rid-abc"
    assert client.deps.keyword.calls[-1]["request_id"] == "rid-abc"
    mine = [ln for ln in cap.lines if ln["requestId"] == "rid-abc"]
    assert {"hybrid search", "request"} <= {ln["msg"] for ln in mine}
    assert all({"ts", "level", "service", "requestId", "msg"} <= set(ln) for ln in cap.lines)
    assert all(ln["service"] == "retrieval-service" for ln in cap.lines)


def test_request_id_generated_when_missing(client):
    r = client.get("/healthz")
    assert re.fullmatch(r"[0-9a-f]{32}", r.headers["X-Request-Id"])


def test_json_formatter_line():
    tok = request_id_var.set("rid-f")
    try:
        rec = logging.LogRecord("x", logging.WARNING, __file__, 1, "hello %s", ("w",), None)
        rec.fields = {"degraded": True}
        line = json.loads(JsonFormatter().format(rec))
    finally:
        request_id_var.reset(tok)
    assert line["requestId"] == "rid-f" and line["msg"] == "hello w" and line["level"] == "WARNING" and line["degraded"] is True


def test_settings_repr_hides_secrets(monkeypatch):
    from retrieval_service.config import Settings

    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-SENTINEL-123")
    monkeypatch.setenv("NEO4J_PASSWORD", "pw-SENTINEL-456")
    s = Settings.from_env()
    assert s.litellm_master_key == "sk-SENTINEL-123"
    assert "SENTINEL" not in repr(s)


# ── 임베딩 클라이언트(AI Gateway, OpenAI 호환) ────────────────────────────────────

def test_gateway_embedder_request_and_response():
    import asyncio

    from retrieval_service.stores import EmbeddingError, GatewayEmbedder

    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["auth"] = req.headers.get("authorization")
        seen["rid"] = req.headers.get("x-request-id")
        seen["body"] = json.loads(req.content)
        n = len(seen["body"]["input"])
        # index 역순으로 돌려줘도 입력 순서로 정렬해야 한다
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [float(i)] * 4} for i in reversed(range(n))]})

    async def go(dim):
        emb = GatewayEmbedder("http://gw:4000", "k-test", "embed", dim, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        tok = request_id_var.set("rid-e")
        try:
            return await emb.embed(["a", "b", "c"], timeout=1)
        finally:
            request_id_var.reset(tok)

    vecs = asyncio.run(go(4))
    assert vecs == [[0.0] * 4, [1.0] * 4, [2.0] * 4]
    assert seen["url"] == "http://gw:4000/v1/embeddings" and seen["auth"] == "Bearer k-test" and seen["rid"] == "rid-e"
    assert seen["body"]["model"] == "embed" and seen["body"]["input"] == ["a", "b", "c"]
    with pytest.raises(EmbeddingError):
        asyncio.run(go(1024))  # 차원 불일치
