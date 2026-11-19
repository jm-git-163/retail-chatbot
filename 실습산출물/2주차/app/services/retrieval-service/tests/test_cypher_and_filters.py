"""템플릿 Cypher 는 platform 파일을 런타임에 읽는다 — 원본 파서(check_data.py)와 같은 결과인지,
필터가 ES·Qdrant 에서 같은 의미인지, 요청 ID 전파 훅."""
import asyncio
import importlib.util

import httpx
import pytest

from retrieval_service.cypher import INGEST_ORDER, QUERY_TEMPLATES, load_ddl, load_statements, parse_statements
from retrieval_service.stores import _qdrant_request_id_hook, es_filter_clauses, es_query, qdrant_filter

from conftest import PLATFORM, WEEK_DIR


def _check_data_module():
    path = WEEK_DIR / "app" / "tools" / "check_data.py"
    spec = importlib.util.spec_from_file_location("w1_check_data", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_statements_equal_platform_file_parser():
    text = (PLATFORM / "neo4j-queries.cypher").read_text(encoding="utf-8")
    ours = load_statements(PLATFORM)
    ref = _check_data_module().cypher_statements(text)
    assert ours == ref  # 같은 파일, 같은 문장(복사본 없음)
    assert set(QUERY_TEMPLATES) | set(INGEST_ORDER) <= set(ours)
    assert "CALL (p)" in ours["product_promotions"] and "$at" in ours["product_promotions"]
    assert "//" not in ours["brand_stores"]


def test_ddl_statements():
    ddl = load_ddl(PLATFORM)
    assert len(ddl) == 8 and all("IF NOT EXISTS" in s for s in ddl)


def test_missing_template_is_an_error(tmp_path):
    (tmp_path / "neo4j-queries.cypher").write_text("// @name product_promotions\nRETURN 1;\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_statements(tmp_path)
    assert parse_statements("// @name a\r\nRETURN 1;") == {"a": "RETURN 1;"}


# ── 필터 의미 동치: 작은 해석기로 ES 절과 Qdrant 필터를 각각 평가해 같은 문서 집합인지 본다 ─────────

DOCS = [
    {"id": 1, "doc_type": "policy", "tags": ["반품", "매장"]},
    {"id": 2, "doc_type": "policy", "tags": ["배송"]},
    {"id": 3, "doc_type": "faq", "tags": ["POL-OMNI"]},
    {"id": 4, "doc_type": "product", "tags": ["여름", "출근"]},
    {"id": 5, "doc_type": "product", "tags": []},
]


def eval_es(clauses, doc):
    for c in clauses:
        if "term" in c:
            (f, v), = c["term"].items()
            if doc.get(f) != v:
                return False
        elif "terms" in c:
            (f, vs), = c["terms"].items()
            if not set(doc.get(f) or []) & set(vs):
                return False
        else:
            raise AssertionError(f"unknown clause {c}")
    return True


def eval_qdrant(flt, doc):
    from qdrant_client import models

    if flt is None:
        return True
    for cond in flt.must or []:
        val = doc.get(cond.key)
        if isinstance(cond.match, models.MatchValue):
            if val != cond.match.value:
                return False
        elif isinstance(cond.match, models.MatchAny):
            if not set(val or []) & set(cond.match.any):
                return False
        else:
            raise AssertionError(f"unknown match {cond.match}")
    return True


@pytest.mark.parametrize("filters, want", [
    (None, {1, 2, 3, 4, 5}),
    ({}, {1, 2, 3, 4, 5}),
    ({"doc_type": "policy"}, {1, 2}),
    ({"tags": ["여름", "배송"]}, {2, 4}),
    ({"doc_type": "policy", "tags": ["매장"]}, {1}),
    ({"doc_type": "faq", "tags": ["여름"]}, set()),
])
def test_filters_same_meaning_on_es_and_qdrant(filters, want):
    es = {d["id"] for d in DOCS if eval_es(es_filter_clauses(filters), d)}
    qd = {d["id"] for d in DOCS if eval_qdrant(qdrant_filter(filters), d)}
    assert es == qd == want


def test_es_query_shape():
    q = es_query("린넨 셔츠", {"doc_type": "product"})
    assert q["bool"]["must"][0]["multi_match"] == {"query": "린넨 셔츠", "fields": ["title", "body"]}
    assert q["bool"]["filter"] == [{"term": {"doc_type": "product"}}]


def test_qdrant_hook_sets_request_id():
    from retrieval_service.logging_setup import request_id_var

    req = httpx.Request("POST", "http://qdrant:6333/collections/kb/points/query")
    tok = request_id_var.set("rid-qd")
    try:
        asyncio.run(_qdrant_request_id_hook(req))
    finally:
        request_id_var.reset(tok)
    assert req.headers["X-Request-Id"] == "rid-qd"
