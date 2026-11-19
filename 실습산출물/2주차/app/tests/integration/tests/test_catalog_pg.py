"""catalog-service ↔ PostgreSQL — TS-S1-03 · TS-S2-02 · TS-CM-11 (W1-P5-01 §3).

catalog-service 는 port-forward(IT_CATALOG_URL)로 직접, TS-CM-11 단계 04 만 게이트웨이(IT_API_GATEWAY_URL) 경유.
DB 대조는 IT_PG_* 로 catalog 스키마를 읽기만 한다.
"""
from __future__ import annotations

import pytest

from itlib import contract

LINEN_SHIRTS_50K = {"P-1003", "P-1021", "P-1023"}


def _ids(body: dict) -> set[str]:
    return {i["id"] for i in body["items"]}


def _get(http, env, path: str, **params):
    return http.get(f"{env.catalog_url}{path}", params=params)


# ---------------------------------------------------------------- TS-S1-03 catalog↔PostgreSQL 조건 검색
def test_ts_s1_03_st01_linen_shirt_under_50000(http, env):
    r = _get(http, env, "/api/catalog/products", categoryId="C-SHIRT", material="린넨", maxPrice=50000)
    assert r.status_code == 200, r.text
    body = r.json()
    assert contract.errors("catalog", "ProductPage", body) == []
    assert _ids(body) == LINEN_SHIRTS_50K
    assert body["total"] == 3
    assert "P-1004" not in _ids(body)
    assert all(i["price"] <= 50000 for i in body["items"]), [(i["id"], i["price"]) for i in body["items"]]


def test_ts_s1_03_st02_no_match_is_empty_not_error(http, env):
    r = _get(http, env, "/api/catalog/products", categoryId="C-SHIRT", material="린넨", maxPrice=20000)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["items"] == []
    assert body["total"] == 0


def test_ts_s1_03_st03_unknown_product_404_problem(http, env):
    r = _get(http, env, "/api/catalog/products/P-9999")
    assert r.status_code == 404, r.text
    body = r.json()
    assert contract.errors("catalog", "Problem", body) == []
    assert body.get("code") and body.get("message")


# ---------------------------------------------------------------- TS-S2-02 진행 중 프로모션 KST 경계
def _promo_ids(http, env, **params) -> set[str]:
    r = _get(http, env, "/api/catalog/promotions", size=50, **params)
    assert r.status_code == 200, (params, r.text)
    return _ids(r.json())


def test_ts_s2_02_st01_active_on_2026_11_14(http, env):
    r = _get(http, env, "/api/catalog/promotions", activeAt="2026-11-14T12:00:00+09:00", size=50)
    assert r.status_code == 200, r.text
    body = r.json()
    assert contract.errors("catalog", "PromotionPage", body) == []
    assert _ids(body) == {"PR-2026-11A", "PR-2026-11B", "PR-2026-11C", "PR-2026-11D"}
    assert body["total"] == 4


def test_ts_s2_02_st02_end_date_last_second_kst_included(http, env):
    assert "PR-2026-11D" in _promo_ids(http, env, productId="P-1023", activeAt="2026-11-30T23:59:59+09:00")


def test_ts_s2_02_st03_next_day_kst_excluded_both_offsets(http, env):
    kst = _promo_ids(http, env, productId="P-1023", activeAt="2026-12-01T00:00:00+09:00")
    utc = _promo_ids(http, env, productId="P-1023", activeAt="2026-11-30T15:30:00Z")  # = KST 12-01 00:30
    assert "PR-2026-11D" not in kst, kst
    assert "PR-2026-11D" not in utc, utc


def test_ts_s2_02_st04_start_date_boundary(http, env):
    at_start = _promo_ids(http, env, activeAt="2026-11-10T00:00:00+09:00")
    before = _promo_ids(http, env, activeAt="2026-11-09T23:59:59+09:00")
    assert "PR-2026-11A" in at_start, at_start
    assert "PR-2026-11A" not in before, before


# ---------------------------------------------------------------- TS-CM-11 Flyway V1·시드 건수·관리 API
CATALOG_TABLES = {"product", "category", "brand", "promotion", "promotion_product", "store", "store_product",
                  "product_pair", "policy_doc"}
SEED_COUNTS = {"product": 30, "category": 6, "brand": 5, "promotion": 6, "store": 3, "policy_doc": 9,
               "store_product": 26, "product_pair": 8}


def test_ts_cm_11_st01_flyway_v1_and_nine_tables(pg, record_property):
    with pg.cursor() as cur:
        cur.execute("SELECT version, success FROM catalog.flyway_schema_history WHERE version = '1'")
        rows = cur.fetchall()
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'catalog' "
                    "AND table_type = 'BASE TABLE' AND table_name <> 'flyway_schema_history'")
        tables = {r[0] for r in cur.fetchall()}
    record_property("catalog_tables", sorted(tables))
    assert rows == [("1", True)], rows
    assert tables == CATALOG_TABLES


def test_ts_cm_11_st02_seed_row_counts(pg, record_property):
    got = {}
    with pg.cursor() as cur:
        for t in SEED_COUNTS:
            cur.execute(f"SELECT count(*) FROM catalog.{t}")  # 테이블 이름은 위 고정 목록에서만 온다
            got[t] = cur.fetchone()[0]
        cur.execute("SELECT doc_type, count(*) FROM catalog.policy_doc GROUP BY doc_type")
        by_type = dict(cur.fetchall())
    record_property("row_counts", got)
    record_property("policy_doc_by_type", by_type)
    assert got == SEED_COUNTS
    assert by_type == {"policy": 8, "brand_guide": 1}


def test_ts_cm_11_st03_admin_paging(http, env):
    seen: list[str] = []
    for page in (0, 1, 2):
        r = _get(http, env, "/api/catalog/products", page=page, size=10)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["items"]) == 10, (page, len(body["items"]))
        assert body["total"] == 30
        seen += [i["id"] for i in body["items"]]
    assert len(seen) == 30 and len(set(seen)) == 30, "세 페이지 합집합 30개·중복 0 이어야 함"
    for path in ("/api/catalog/promotions", "/api/catalog/policies"):
        r = _get(http, env, path)
        assert r.status_code == 200, (path, r.text)
        assert {"page", "size", "total"} <= set(r.json()), (path, list(r.json()))


def _p1023_row(pg):
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM catalog.product")
        n = cur.fetchone()[0]
        cur.execute("SELECT row_to_json(p)::text FROM catalog.product p WHERE id = 'P-1023'")
        row = cur.fetchone()
    return n, row


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_ts_cm_11_st04_write_methods_rejected_via_gateway(http, env, pg, method, record_property):
    before = _p1023_row(pg)
    r = http.request(method, f"{env.api_gateway_url}/api/catalog/products/P-1023", json={"name": "변조 시도"})
    record_property("status", r.status_code)
    after = _p1023_row(pg)
    assert r.status_code in (404, 405), (method, r.status_code, r.text[:200])
    assert after == before, "쓰기 시도 뒤 product 행 수·P-1023 값이 바뀌었다"
