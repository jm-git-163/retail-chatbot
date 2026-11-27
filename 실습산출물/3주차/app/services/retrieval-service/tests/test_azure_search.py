"""W3-P4-01 AI Search 어댑터 — 가짜 REST 서버(httpx.MockTransport)로 요청 모양·색인 병합·하이브리드·계약을 확인한다.

가짜 서버는 공식 문서의 REST 모양(api-version 쿼리, docs/index 의 @search.action, docs/search 의 search·vectorQueries·filter)만
흉내 낸다. 실제 ko.lucene 분석·HNSW·RRF 점수는 클라우드에서만 잴 수 있다 → scripts/live_check_azure.py(W3-P8-01 미실행 항목).
"""
from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import replace

import httpx
import pytest

from retrieval_service.chunking import point_id
from retrieval_service.cypher import load_ddl, load_statements
from retrieval_service.entities import EntityDictionary
from retrieval_service.identity import TokenProvider
from retrieval_service.service import Deps, hybrid_search, ingest_seed
from retrieval_service.stores_azure import (AzureKeywordStore, AzureSearchClient, AzureVectorStore, odata_filter,
                                            to_search_doc)

from conftest import PLATFORM, SEED, FakeEmbedder, FakeGraph

API = "2026-04-01"
KEY_RE = re.compile(r"^[A-Za-z0-9_\-=]{1,1024}$")


class FakeSearchService:
    """인덱스 1개짜리 가짜 AI Search. 받은 요청을 모두 기록한다."""

    def __init__(self):
        self.index_def = None
        self.synonyms = None
        self.docs: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.fail_status = 0
        self.fail_index_after: int | None = None

    def _filter(self, d: dict, f: str | None) -> bool:
        if not f:
            return True
        m = re.search(r"doc_type eq '([^']*)'", f)
        if m and d.get("doc_type") != m.group(1):
            return False
        m = re.search(r"search\.in\(t, '([^']*)', '\|'\)", f)
        if m and not set(d.get("tags") or []) & set(m.group(1).split("|")):
            return False
        return True

    def handler(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        self.requests.append({"method": req.method, "path": req.url.path, "params": dict(req.url.params),
                              "headers": dict(req.headers), "body": body})
        if self.fail_status:
            return httpx.Response(self.fail_status, json={"error": {"message": "boom"}})
        assert req.url.params.get("api-version") == API
        p = req.url.path
        if req.method == "GET" and p == "/indexes/kb-v1":
            return httpx.Response(200 if self.index_def else 404, json=self.index_def or {})
        if req.method == "PUT" and p.startswith("/synonymmaps/"):
            self.synonyms = body
            return httpx.Response(201, json=body)
        if req.method == "PUT" and p == "/indexes/kb-v1":
            self.index_def = body
            return httpx.Response(201, json=body)
        if p == "/indexes/kb-v1/docs/index":
            out = []
            for d in body["value"]:
                action = d.pop("@search.action")
                assert action == "upload", action  # 문서 통째로(텍스트+벡터 한 번에)
                assert KEY_RE.match(d["id"]), d["id"]
                if self.fail_index_after is not None and len(self.docs) >= self.fail_index_after:
                    return httpx.Response(503, json={"error": {"message": "throttled"}})
                self.docs[d["id"]] = d
                out.append({"key": d["id"], "status": True, "statusCode": 200})
            return httpx.Response(200, json={"value": out})
        if p == "/indexes/kb-v1/docs/search":
            return httpx.Response(200, json={"value": self.search(body)})
        return httpx.Response(400, json={"error": {"message": f"unexpected {req.method} {p}"}})

    def _text_rank(self, q: str, f) -> list[dict]:
        terms = [t for t in q.split() if t]
        scored = []
        for d in self.docs.values():
            if self._filter(d, f):
                s = sum((d.get("title", "") + " " + d.get("body", "")).count(t) for t in terms)
                if s:
                    scored.append((-s, d["chunk_id"], d))
        return [d for *_, d in sorted(scored, key=lambda x: (x[0], x[1]))]

    def _vec_rank(self, v, k, f) -> list[dict]:
        scored = [(-sum(a * b for a, b in zip(v, d["content_vector"])), d["chunk_id"], d)
                  for d in self.docs.values() if "content_vector" in d and self._filter(d, f)]
        return [d for *_, d in sorted(scored, key=lambda x: (x[0], x[1]))[:k]]

    def search(self, b: dict) -> list[dict]:
        if b.get("search") == "*":
            return []
        f, top = b.get("filter"), b.get("top", 50)
        vq = (b.get("vectorQueries") or [None])[0]
        if b.get("search") and vq:  # 하이브리드: RRF(k=60)
            score: dict[str, float] = {}
            for ranked in (self._text_rank(b["search"], f), self._vec_rank(vq["vector"], vq["k"], f)):
                for r, d in enumerate(ranked, 1):
                    score[d["id"]] = score.get(d["id"], 0) + 1 / (60 + r)
            ranked = sorted(score, key=lambda i: (-score[i], self.docs[i]["chunk_id"]))
            hits = [self.docs[i] for i in ranked]
        elif vq:
            hits = self._vec_rank(vq["vector"], vq["k"], f)
        else:
            hits = self._text_rank(b["search"], f)
        sel = b["select"].split(",")
        return [{"@search.score": 1.0, **{k: d.get(k) for k in sel}} for d in hits[:top]]


@pytest.fixture
def svc():
    return FakeSearchService()


@pytest.fixture
def azure_deps(settings, svc):
    s = replace(settings, search_backend="azure")
    c = AzureSearchClient("https://fake.search.windows.net", "kb-v1", API, PLATFORM / "aisearch-index-kb.json",
                          PLATFORM / "aisearch-synonyms-kb.json", 1.0, api_key="test-only",
                          client=httpx.AsyncClient(transport=httpx.MockTransport(svc.handler)))
    stmts = load_statements(PLATFORM)
    return Deps(settings=s, keyword=AzureKeywordStore(c), vector=AzureVectorStore(c), graph=FakeGraph(stmts),
                embedder=FakeEmbedder(), entities=EntityDictionary.from_seed(SEED), statements=stmts, ddl=load_ddl(PLATFORM))


def test_odata_filter_semantics():
    assert odata_filter(None) is None
    assert odata_filter({"doc_type": "policy"}) == "doc_type eq 'policy'"
    assert odata_filter({"doc_type": "it's", "tags": ["반품", "교환, 매장"]}) == \
        "doc_type eq 'it''s' and tags/any(t: search.in(t, '반품|교환, 매장', '|'))"
    with pytest.raises(ValueError):
        odata_filter({"tags": ["a|b"]})


def test_search_doc_key_is_allowed_and_matches_qdrant_point_id():
    d = to_search_doc({"doc_id": "POL-OMNI", "chunk_id": "POL-OMNI#제1조", "title": "t", "body": "b",
                       "doc_type": "policy", "source": "s", "valid_from": "2026-03-01", "tags": []})
    assert d["id"] == point_id("POL-OMNI#제1조") and KEY_RE.match(d["id"])
    assert d["valid_from"] == "2026-03-01T00:00:00+09:00"


def test_index_definition_matches_es_and_qdrant():
    idx = json.loads((PLATFORM / "aisearch-index-kb.json").read_text(encoding="utf-8"))
    es = json.loads((PLATFORM / "es-index-kb.json").read_text(encoding="utf-8"))
    qd = json.loads((PLATFORM / "qdrant-kb.json").read_text(encoding="utf-8"))
    fields = {f["name"]: f for f in idx["fields"]}
    # ES 매핑의 모든 필드가 있다(+ 키 id, 벡터 content_vector)
    assert set(es["mappings"]["properties"]) <= set(fields)
    assert [f["name"] for f in idx["fields"] if f.get("key")] == ["id"]
    for name in ("title", "body"):
        assert fields[name]["analyzer"] == "ko.lucene" and fields[name]["synonymMaps"] == ["kb-synonyms"]
    v = fields["content_vector"]
    assert v["type"] == "Collection(Edm.Single)" and v["dimensions"] == qd["collection"]["vectors"]["size"] == 1024
    algo = idx["vectorSearch"]["algorithms"][0]
    assert algo["kind"] == "hnsw" and algo["hnswParameters"]["metric"] == qd["collection"]["vectors"]["distance"].lower()
    # Qdrant 페이로드 인덱스 = AI Search filterable
    for p in qd["payload_indexes"]:
        assert fields[p["field_name"]].get("filterable"), p["field_name"]


def test_synonyms_cover_every_es_compound_rule():
    es = json.loads((PLATFORM / "es-index-kb.json").read_text(encoding="utf-8"))
    rules = es["settings"]["analysis"]["tokenizer"]["ko_nori_mixed"]["user_dictionary_rules"]
    compounds = {r.split()[0]: " ".join(r.split()[1:]) for r in rules if len(r.split()) > 1}
    syn = json.loads((PLATFORM / "aisearch-synonyms-kb.json").read_text(encoding="utf-8"))
    assert syn["format"] == "solr"
    lines = dict(line.split(", ", 1) for line in syn["synonyms"].splitlines())
    assert lines == compounds


def test_ingest_merges_text_and_vector_into_one_document(azure_deps, svc):
    r = asyncio.run(ingest_seed(azure_deps))
    assert r["es_indexed"] == r["qdrant_upserted"] == r["chunks"] == len(svc.docs)
    assert svc.index_def["name"] == "kb-v1" and svc.synonyms["name"] == "kb-synonyms"
    # 모든 문서에 텍스트와 벡터가 함께 있다(문서 단위 upload 한 번)
    assert all("title" in d and len(d["content_vector"]) == 1024 for d in svc.docs.values())
    # 두 번째 실행: 인덱스는 다시 만들지 않고(동의어 맵만 갱신) 같은 키로 덮어쓴다(멱등)
    n = len(svc.docs)
    asyncio.run(ingest_seed(azure_deps))
    puts = [q["path"] for q in svc.requests if q["method"] == "PUT"]
    assert len(svc.docs) == n and puts.count("/indexes/kb-v1") == 1 and puts.count("/synonymmaps/kb-synonyms") == 2


def test_split_mode_keeps_ranks_and_sends_two_queries(azure_deps, svc, contract):
    asyncio.run(ingest_seed(azure_deps))
    svc.requests.clear()
    out = asyncio.run(hybrid_search(azure_deps, "반품 매장", 5, None, {"doc_type": "policy"}))
    contract("HybridResponse", out)
    bodies = [q["body"] for q in svc.requests if q["path"].endswith("/docs/search")]
    assert len(bodies) == 2
    assert {"search" in b for b in bodies} == {True, False}
    assert all(b["filter"] == "doc_type eq 'policy'" for b in bodies)
    assert out["hits"] and out["degraded"] is False
    assert any(h["bm25_rank"] for h in out["hits"]) and any(h["vector_rank"] for h in out["hits"])


def test_native_mode_is_single_hybrid_request(azure_deps, svc, contract):
    asyncio.run(ingest_seed(azure_deps))
    svc.requests.clear()
    deps = replace(azure_deps, settings=replace(azure_deps.settings, hybrid_mode="native"))
    out = asyncio.run(hybrid_search(deps, "반품 매장", 3, 10, {"tags": ["반품"]}))
    contract("HybridResponse", out)
    bodies = [q["body"] for q in svc.requests if q["path"].endswith("/docs/search")]
    assert len(bodies) == 1
    b = bodies[0]
    assert b["search"] == "반품 매장" and b["vectorQueries"][0]["k"] == 10 and b["vectorQueries"][0]["fields"] == "content_vector"
    assert b["top"] == 10 and "search.in(t, '반품', '|')" in b["filter"]
    assert len(out["hits"]) == 3 and all(h["vector_rank"] is None for h in out["hits"])
    scores = [h["score"] for h in out["hits"]]
    assert scores == sorted(scores, reverse=True)


def test_native_mode_embedding_failure_degrades_to_keyword(azure_deps, svc, contract):
    asyncio.run(ingest_seed(azure_deps))
    svc.requests.clear()
    deps = replace(azure_deps, settings=replace(azure_deps.settings, hybrid_mode="native"))
    deps.embedder.fail = RuntimeError("gateway down")
    out = asyncio.run(hybrid_search(deps, "반품", 3, None, None))
    contract("HybridResponse", out)
    assert out["degraded"] is True and out["hits"]
    bodies = [q["body"] for q in svc.requests if q["path"].endswith("/docs/search")]
    assert len(bodies) == 1 and "vectorQueries" not in bodies[0]


def test_search_outage_is_503_problem(azure_deps, svc):
    from retrieval_service.service import ServiceError

    svc.fail_status = 503
    for mode in ("split", "native"):
        deps = replace(azure_deps, settings=replace(azure_deps.settings, hybrid_mode=mode))
        with pytest.raises(ServiceError) as e:
            asyncio.run(hybrid_search(deps, "반품", 3, None, None))
        assert e.value.status == 503


class FakeCred:
    def __init__(self):
        self.calls = 0

    def get_token(self, scope):
        self.calls += 1

        class T:
            token = f"tok-{self.calls}"
            expires_on = 1_000_000 + 3600

        assert scope == "https://search.azure.com/.default"
        return T()


def test_entra_token_header_and_cache(svc):
    now = [1_000_000.0]
    cred = FakeCred()
    tp = TokenProvider("https://search.azure.com/.default", credential=cred, clock=lambda: now[0])
    c = AzureSearchClient("https://fake.search.windows.net", "kb-v1", API, PLATFORM / "aisearch-index-kb.json",
                          PLATFORM / "aisearch-synonyms-kb.json", 1.0, token=tp,
                          client=httpx.AsyncClient(transport=httpx.MockTransport(svc.handler)))
    asyncio.run(c.ping())
    asyncio.run(c.ping())
    h = svc.requests[-1]["headers"]
    assert h["authorization"] == "Bearer tok-1" and "api-key" not in h and cred.calls == 1
    now[0] += 3600 - 200  # 만료 5분 전 안쪽 → 새로 받는다
    asyncio.run(c.ping())
    assert svc.requests[-1]["headers"]["authorization"] == "Bearer tok-2"
    assert "tok" not in repr(tp) and "tok" not in repr(c)


def test_ingest_disabled_on_query_pods(client):
    client.deps.settings = replace(client.deps.settings, ingest_enabled=False)
    r = client.post("/ingest/seed")
    assert r.status_code == 403 and r.json()["code"] == "INGEST_DISABLED"


def test_backend_selection_rejects_unknown(settings):
    from retrieval_service.app import build_real_deps

    with pytest.raises(ValueError):
        build_real_deps(replace(settings, search_backend="solr"))
    with pytest.raises(ValueError):
        build_real_deps(replace(settings, search_backend="azure", azure_search_endpoint=""))
    # 정상 조합은 연결 없이 만들어진다(연결은 첫 호출 때)
    d = build_real_deps(replace(settings, search_backend="azure", graph_backend="age",
                                azure_search_endpoint="https://x.search.windows.net"))
    assert type(d.keyword).__name__ == "AzureKeywordStore" and type(d.graph).__name__ == "AgeGraphStore"
    assert set(d.statements) >= {"product_promotions", "ingest_products"}
    assert all(s.startswith("/*sql*/") for s in d.ddl) and math.isfinite(len(d.ddl))


def test_write_is_atomic_per_document(azure_deps, svc):
    """텍스트와 벡터를 따로 쓰지 않는다 — 색인 도중 실패해도 '벡터 없는 문서'가 남지 않는다(R1 차단 6)."""
    from retrieval_service.service import ServiceError  # noqa: F401

    svc.fail_index_after = 0
    with pytest.raises(Exception):
        asyncio.run(ingest_seed(azure_deps))
    assert svc.docs == {}
    svc.fail_index_after = None
    asyncio.run(ingest_seed(azure_deps))
    assert all({"title", "body", "content_vector"} <= set(d) for d in svc.docs.values())


def test_schema_not_managed_by_pods(azure_deps, svc):
    """Azure: 파드는 인덱스·동의어 맵을 만들지 않는다(서비스 설정 권한 없음) — 데이터 쓰기만."""
    azure_deps.keyword.c.manage_schema = False
    asyncio.run(ingest_seed(azure_deps))
    assert not [q for q in svc.requests if q["method"] in ("PUT", "GET")]
    assert svc.docs  # 데이터는 썼다


def test_simple_syntax_is_escaped(azure_deps, svc, contract):
    from retrieval_service.stores_azure import escape_simple

    assert escape_simple("세미-와이드 (린넨) 50%") == r"세미\-와이드 \(린넨\) 50%"
    asyncio.run(ingest_seed(azure_deps))
    svc.requests.clear()
    asyncio.run(hybrid_search(azure_deps, "반품-교환", 3, None, None))
    b = next(q["body"] for q in svc.requests if "search" in (q["body"] or {}))
    assert b["search"] == r"반품\-교환"


def test_production_wiring_reuses_one_token(settings, monkeypatch):
    """운영 배선(build_real_deps)에서 토큰 공급자가 1개이고 요청마다 새로 받지 않는다(R1 차단 1)."""
    from retrieval_service import identity
    from retrieval_service.app import build_real_deps

    cred = FakeCred()
    monkeypatch.setattr(identity, "default_credential", lambda: cred)
    d = build_real_deps(replace(settings, search_backend="azure", azure_search_endpoint="https://fake.search.windows.net"))
    c = d.keyword.c
    assert d.vector.c is c and isinstance(c._token, TokenProvider)

    seen = []

    def handler(req):
        seen.append(req.headers.get("authorization"))
        return httpx.Response(200, json={"value": []})

    c.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(identity.time, "time", lambda: 1_000_000.0)
    c._token._clock = lambda: 1_000_000.0

    async def three():
        for _ in range(3):
            await c.ping()

    asyncio.run(three())
    assert seen == ["Bearer tok-1"] * 3 and cred.calls == 1


def test_native_respects_total_time_budget(azure_deps, svc):
    """임베딩이 느려도 임베딩 + 검색 합계가 search_timeout_s 를 넘지 않는다(R1: 4 + 4.5초 순차 대기 수정)."""
    import time

    asyncio.run(ingest_seed(azure_deps))
    s = replace(azure_deps.settings, hybrid_mode="native", search_timeout_s=0.6, embed_timeout_s=0.5)
    deps = replace(azure_deps, settings=s)
    deps.embedder.delay = 0.45  # 예산 안이지만 검색에 남는 시간은 0.15초

    async def slow_hybrid(*a, **k):
        await asyncio.sleep(0.5)
        return []

    deps.vector.hybrid = slow_hybrid
    t0 = time.perf_counter()
    with pytest.raises(Exception):
        asyncio.run(hybrid_search(deps, "반품", 3, None, None))
    assert time.perf_counter() - t0 < 0.75
