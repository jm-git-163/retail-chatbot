"""retrieval-service ↔ Elasticsearch·Qdrant·Neo4j — TS-S2-03 · TS-S3-03 · TS-CM-12 (W1-P5-01 §3).

retrieval-service 는 port-forward(IT_RETRIEVAL_URL), 저장소 건수 대조는 IT_ES_URL·IT_QDRANT_URL·IT_NEO4J_* 로 직접 읽는다.
ES 별칭·Qdrant 별칭 이름 kb 는 retrieval-service 설정 기본값(ES_ALIAS·QDRANT_ALIAS)이다.
"""
from __future__ import annotations

import math
import re
import threading

import httpx
import pytest

from itlib import contract, seed

AT = "2026-11-14T12:00:00+09:00"
OMNI_Q = "온라인에서 산 걸 매장에서 반품할 수 있어?"
KB_ALIAS = "kb"
CHUNKS = 77


def _graph(http, env, query: str, at: str) -> dict:
    r = http.post(f"{env.retrieval_url}/search/graph", json={"query": query, "at": at})
    assert r.status_code == 200, r.text
    body = r.json()
    assert contract.errors("retrieval", "GraphResponse", body) == []
    return body


def _hops(path: list[str]) -> int:
    return sum(1 for x in path if x.startswith("-[") or x.startswith("<-["))


def _rows(facts: list[dict], obj: str) -> list[dict]:
    return [f for f in facts if f["object"] == obj]


# ---------------------------------------------------------------- TS-S2-03 그래프 경로·상태
def test_ts_s2_03_st01_direct_and_category_paths_one_row_each(http, env, record_property):
    body = _graph(http, env, "린넨 레귤러 셔츠에 적용되는 프로모션", AT)
    facts = [f for f in body["facts"] if f["subject"] == "P-1023"]
    record_property("template", body["template"])
    record_property("facts", [(f["object"], f.get("properties", {}).get("status"), f["path"]) for f in facts])
    assert body["template"] == "product_promotions"
    objs = [f["object"] for f in facts]
    assert len(objs) == len(set(objs)), f"프로모션당 1행이어야 함(중복): {objs}"
    d = _rows(facts, "PR-2026-11D")
    assert len(d) == 1, d
    assert d[0]["properties"]["status"] == "active"
    assert "-[:APPLIES_TO]->" in d[0]["path"] and _hops(d[0]["path"]) == 1, d[0]["path"]
    c = _rows(facts, "PR-2026-07")
    assert len(c) == 1, c
    assert c[0]["properties"]["status"] == "ended"
    assert any("IN_CATEGORY" in x for x in c[0]["path"]), c[0]["path"]


def test_ts_s2_03_st02_cardigan_two_hop_category_path(http, env, record_property):
    body = _graph(http, env, "캐시미어 터치 가디건 할인", AT)
    rows = _rows(body["facts"], "PR-2026-11A")
    record_property("rows", [(f["subject"], f["path"]) for f in rows])
    assert len(rows) == 1, rows
    path = rows[0]["path"]
    knit_names = {"C-KNIT", seed.categories()["C-KNIT"]["name"]}  # 경로의 Category 표기는 이름(neo4j-queries.cypher)
    assert _hops(path) == 2, path
    assert path[0] == "(Promotion PR-2026-11A)", path
    assert any(x.startswith("(Category ") and x[len("(Category "):-1] in knit_names for x in path), path
    assert path[-1] == "(Product P-1012)", path
    assert "-[:APPLIES_TO]->" in path and "<-[:IN_CATEGORY]-" in path, path


def test_ts_s2_03_st03_status_ended_after_end_date(http, env):
    body = _graph(http, env, "린넨 레귤러 셔츠에 적용되는 프로모션", "2026-12-01T00:00:00+09:00")
    d = _rows([f for f in body["facts"] if f["subject"] == "P-1023"], "PR-2026-11D")
    assert len(d) == 1, d
    assert d[0]["properties"]["status"] == "ended"


# ---------------------------------------------------------------- TS-S3-03 hybrid RRF
@pytest.fixture(scope="module")
def omni_hybrid(env):
    with httpx.Client(timeout=30) as c:
        r = c.post(f"{env.retrieval_url}/search/hybrid",
                   json={"query": OMNI_Q, "top_k": 5, "filters": {"doc_type": "policy"}})
    return r


def test_ts_s3_03_st01_policy_filter_and_omni_top3(omni_hybrid, record_property):
    r = omni_hybrid
    assert r.status_code == 200, r.text
    body = r.json()
    record_property("hits", [(h["doc_id"], h.get("bm25_rank"), h.get("vector_rank"), h["source"]) for h in body["hits"]])
    assert contract.errors("retrieval", "HybridResponse", body) == []
    assert body["degraded"] is False
    assert 0 < len(body["hits"]) <= 5
    assert all(h.get("doc_type") == "policy" for h in body["hits"]), [h.get("doc_type") for h in body["hits"]]
    for h in body["hits"]:  # source = 문서명 + 조항 번호(예 "… 정책(합성) 제1조")
        m = re.search(r"제\s*\d+\s*조", h["source"])
        assert m, ("source 에 조항 번호 없음", h["source"])
        assert h["source"][:m.start()].strip(), ("source 에 문서명 없음", h["source"])
    assert "POL-OMNI" in [h["doc_id"] for h in body["hits"][:3]]


def test_ts_s3_03_st02_rrf_score_recomputed(omni_hybrid):
    hits = omni_hybrid.json()["hits"]
    assert hits
    for h in hits:
        expect = sum(1.0 / (60 + r) for r in (h.get("bm25_rank"), h.get("vector_rank")) if r is not None)
        assert math.isclose(h["score"], expect, rel_tol=0, abs_tol=1e-9), (h["doc_id"], h["score"], expect)
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True), scores


def test_ts_s3_03_st03_unfiltered_query_has_sources(http, env):
    r = http.post(f"{env.retrieval_url}/search/hybrid", json={"query": "여름 린넨 셔츠 할인", "top_k": 5})
    assert r.status_code == 200, r.text
    hits = r.json()["hits"]
    assert len(hits) >= 3, len(hits)
    assert all(h.get("source", "").strip() for h in hits)


# ---------------------------------------------------------------- TS-CM-12 ingest 멱등
def _graph_counts(neo4j_driver) -> tuple[int, int]:
    with neo4j_driver.session() as s:
        n = s.run("MATCH (n) RETURN count(n) AS c").single()["c"]
        r = s.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
    return n, r


@pytest.fixture(scope="module")
def ingest_twice(env, neo4j_driver):
    """1회 → Neo4j 건수 → 2회 → Neo4j 건수. 색인은 멱등(삭제 없음, 같은 ID 덮어쓰기)."""
    out = {}
    with httpx.Client(timeout=httpx.Timeout(900, connect=5)) as c:
        r1 = c.post(f"{env.retrieval_url}/ingest/seed")
        out["r1"] = r1
        out["g1"] = _graph_counts(neo4j_driver) if r1.status_code == 200 else None
        r2 = c.post(f"{env.retrieval_url}/ingest/seed")
        out["r2"] = r2
        out["g2"] = _graph_counts(neo4j_driver) if r2.status_code == 200 else None
    return out


def test_ts_cm_12_st01_first_ingest_counts(ingest_twice, record_property):
    r = ingest_twice["r1"]
    assert r.status_code == 200, r.text
    body = r.json()
    record_property("ingest1", body)
    assert contract.errors("retrieval", "IngestResult", body) == []
    assert (body["chunks"], body["es_indexed"], body["qdrant_upserted"]) == (CHUNKS, CHUNKS, CHUNKS)


def test_ts_cm_12_st02_second_ingest_same_and_no_duplicates(ingest_twice, es, qdrant, record_property):
    r1, r2 = ingest_twice["r1"], ingest_twice["r2"]
    assert r2.status_code == 200, r2.text
    assert r1.status_code == 200
    record_property("ingest2", r2.json())
    assert r2.json() == r1.json()
    es_count = es.count(index=KB_ALIAS)["count"]
    qd_count = qdrant.count(collection_name=KB_ALIAS, exact=True).count
    record_property("es_count", es_count)
    record_property("qdrant_count", qd_count)
    record_property("neo4j_counts", {"after1": ingest_twice["g1"], "after2": ingest_twice["g2"]})
    assert es_count == CHUNKS
    assert qd_count == CHUNKS
    assert ingest_twice["g1"] == ingest_twice["g2"]


def test_ts_cm_12_st03_concurrent_ingest_one_409(env, ingest_twice, record_property):
    results: list[httpx.Response] = []
    barrier = threading.Barrier(2)

    def go():
        with httpx.Client(timeout=httpx.Timeout(900, connect=5)) as c:
            barrier.wait()
            results.append(c.post(f"{env.retrieval_url}/ingest/seed"))

    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    codes = sorted(r.status_code for r in results)
    record_property("statuses", codes)
    assert codes == [200, 409], [(r.status_code, r.text[:200]) for r in results]
    conflict = next(r for r in results if r.status_code == 409).json()
    assert contract.errors("retrieval", "Problem", conflict) == []
