"""W3-P4-02 PostgreSQL + Apache AGE 어댑터 — 문장 변환 단위 시험 + (AGE 가 떠 있을 때만) 실제 DB 동등성 시험.

실제 DB 시험: 환경 변수 AGE_TEST_HOST(·AGE_TEST_PORT·AGE_TEST_PASSWORD) 가 있으면 돈다.
  docker run -d --name age-test -p 127.0.0.1:15432:5432 -e POSTGRES_PASSWORD=<임시값> apache/age:release_PG17_1.7.0
비superuser(Azure 와 같은 권한 구조) 시험: AGE_LP_HOST·AGE_LP_PORT(기본 15433)·AGE_TEST_PASSWORD —
  docker run -d --name age-azlike -p 127.0.0.1:15433:5432 -e POSTGRES_PASSWORD=<임시값> apache/age:release_PG17_1.7.0 -c shared_preload_libraries=age
기대값은 Neo4j 판 시드로 손으로 계산한 값이 아니라, 같은 시드에서 '정의상' 나와야 하는 사실(시드 파일에서 직접 계산)이다.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import pytest

from retrieval_service.chunking import load_graph_seed
from retrieval_service.cypher import INGEST_ORDER, QUERY_TEMPLATES, load_statements
from retrieval_service.stores_age import (SQL_PREFIX, AgeGraphStore, age_params, build_sql, kst_date,
                                          load_age_ddl, load_age_statements, parse_agtype, return_columns)

from conftest import PLATFORM, SEED

NEO4J_COLUMNS = {
    "product_promotions": ["subject", "relation", "object", "paths", "status", "starts_on", "ends_on", "channel", "stackable"],
    "category_promotions": ["subject", "relation", "object", "scopes", "paths", "status", "starts_on", "ends_on", "channel", "stackable"],
    "product_co_purchase": ["subject", "relation", "object", "name", "price", "path"],
    "brand_stores": ["subject", "relation", "object", "name", "product_ids", "path"],
}


def test_age_templates_return_same_columns_as_neo4j():
    age = load_age_statements(PLATFORM)
    neo = load_statements(PLATFORM)
    assert set(neo) == set(age)
    for name in QUERY_TEMPLATES:
        assert return_columns(age[name]) == NEO4J_COLUMNS[name], name


def test_age_statements_avoid_unsupported_neo4j_features():
    age = load_age_statements(PLATFORM)
    for name, st in age.items():
        assert not re.search(r"\bCALL\s*[({]", st), name             # CALL{} 서브쿼리는 AGE 1.7.0 에서 구문 오류(실측). UNION 은 동작
        assert "date(" not in st and "datetime(" not in st, name       # 시간 함수 없음
        assert not re.search(r"WHERE[^\n]*\(\w+:\w+\)", st), name       # 레이블 조건은 label(x) = '…' 로


def test_return_columns_parsing():
    assert return_columns("MATCH (n) RETURN count(n) AS c") == ["c"]
    assert return_columns("MATCH (n) RETURN DISTINCT n.id AS a, [x IN [1,2] | x] AS b ORDER BY a LIMIT 3;") == ["a", "b"]
    assert return_columns("MATCH (n) WITH n RETURN {k: n.id, j: 'a, b'} AS m") == ["m"]
    assert return_columns("UNWIND $rows AS r MERGE (c:Category {id: r.id})") == []
    with pytest.raises(ValueError):
        return_columns("MATCH (n) RETURN n.id")


def test_build_sql_shape():
    sql, cols = build_sql("retail_graph", "MATCH (n:Product {id: $pid}) RETURN n.id AS id;", True)
    assert sql == ("SELECT * FROM ag_catalog.cypher('retail_graph', $$ MATCH (n:Product {id: $pid}) RETURN n.id AS id $$, %s) "
                   'AS ("id" ag_catalog.agtype)')
    sql, cols = build_sql("g", "UNWIND [1] AS x MERGE (:A {v: x})", False)
    assert sql.endswith('$$) AS ("_unused" ag_catalog.agtype)') and "%s" not in sql
    with pytest.raises(ValueError):
        build_sql("g; DROP TABLE x", "MATCH (n) RETURN n AS n", False)


def test_parse_agtype_values():
    assert parse_agtype('"P-1023"') == "P-1023"
    assert parse_agtype("39000") == 39000
    assert parse_agtype('["a", "b::numeric"]') == ["a", "b::numeric"]  # 문자열 안의 :: 는 그대로
    assert parse_agtype("12.5::numeric") == 12.5
    assert parse_agtype(None) is None
    assert parse_agtype('{"k": [1, 2]}') == {"k": [1, 2]}


def test_at_becomes_kst_date():
    assert kst_date("2026-11-14T12:00:00+09:00") == "2026-11-14"
    assert kst_date("2026-11-14T16:30:00+00:00") == "2026-11-15"   # UTC 16:30 = KST 다음날 01:30
    assert age_params({"pid": "P-1", "at": "2026-06-30T23:59:59+09:00"}) == {"pid": "P-1", "today": "2026-06-30"}
    with pytest.raises(ValueError):
        kst_date("2026-11-14T12:00:00")


def test_ddl_is_sql_and_graph_name_checked():
    ddl = load_age_ddl(PLATFORM, "retail_graph")
    assert ddl and all(s.startswith(SQL_PREFIX) for s in ddl)
    assert any("create_graph('retail_graph')" in s for s in ddl)
    assert sum("CREATE UNIQUE INDEX" in s for s in ddl) == 5
    with pytest.raises(ValueError):
        load_age_ddl(PLATFORM, "x'; drop")


def test_reader_grants_are_issued_by_owner_and_quoted():
    ddl = load_age_ddl(PLATFORM, "retail_graph", "id-retail-retrieval")
    tail = [s[len(SQL_PREFIX):] for s in ddl[-3:]]
    assert tail[0] == 'GRANT USAGE ON SCHEMA "retail_graph" TO "id-retail-retrieval"'
    assert tail[1] == 'GRANT SELECT ON ALL TABLES IN SCHEMA "retail_graph" TO "id-retail-retrieval"'
    assert "ALTER DEFAULT PRIVILEGES" in tail[2]
    assert len(load_age_ddl(PLATFORM, "retail_graph")) == len(ddl) - 3
    with pytest.raises(ValueError):
        load_age_ddl(PLATFORM, "g", 'x"; DROP ROLE y; --')


def test_run_time_limit_covers_lock_wait_and_connect():
    """연결이 멈춰도(연결·잠금 대기 포함) timeout 안에 끝난다 — 두 번째 호출도 잠금을 무한정 기다리지 않는다(R1·R2 지시 8)."""
    import time

    s = AgeGraphStore("h", 5432, "d", "u", "g", 1.0, password="x")
    connects = []

    async def slow_connect():
        connects.append(1)
        await asyncio.sleep(5)

    s._connect = slow_connect

    async def two_calls():
        t0 = time.perf_counter()
        r = await asyncio.gather(s.run("MATCH (n) RETURN n.id AS i", {}, timeout=0.3),
                                 s.run("MATCH (n) RETURN n.id AS i", {}, timeout=0.3), return_exceptions=True)
        return r, time.perf_counter() - t0

    loop = asyncio.SelectorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    try:
        results, took = loop.run_until_complete(two_calls())
    finally:
        loop.close()
    assert all(isinstance(x, asyncio.TimeoutError) for x in results), results
    assert took < 0.8  # 각자 0.3초 상한(둘째는 잠금 대기 중 시간 초과)


def test_repr_hides_password():
    s = AgeGraphStore("h", 5432, "d", "u", "g", 1.0, password="secret-value")
    assert "secret-value" not in repr(s)


# ── 실제 AGE(선택) ─────────────────────────────────────────────────────────────

AGE_HOST = os.environ.get("AGE_TEST_HOST")
_LOOP = None


def arun(coro):
    """실DB 시험은 루프 하나로 — 연결이 루프에 묶이기 때문. Windows 기본(Proactor) 루프는 psycopg 비동기를 못 쓰므로
    Selector 루프를 쓴다(운영 리눅스 컨테이너는 기본 루프로 문제없음)."""
    global _LOOP
    if _LOOP is None:
        _LOOP = asyncio.SelectorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    return _LOOP.run_until_complete(coro)
live = pytest.mark.skipif(not AGE_HOST, reason="AGE_TEST_HOST 없음(로컬 AGE 컨테이너가 있을 때만)")


def expected_from_seed(rows: dict, today: str) -> dict:
    """시드에서 직접 계산한 정답(그래프 DB 없이) — 템플릿 의미(neo4j-queries.cypher 주석)를 그대로 옮긴 것."""
    cat_of = {r["id"]: r["category_id"] for r in rows["ingest_products"]}
    brand_of = {r["id"]: r["brand_id"] for r in rows["ingest_products"]}
    promo = {r["id"]: r for r in rows["ingest_promotions"]}

    def status(p):
        return "upcoming" if today < p["starts_on"] else "ended" if today > p["ends_on"] else "active"

    prod_promos: dict[str, set] = defaultdict(set)
    cat_promos: dict[str, dict] = defaultdict(lambda: defaultdict(set))
    for t in rows["ingest_promotion_targets"]:
        if t.get("product_id"):
            prod_promos[t["product_id"]].add(t["promotion_id"])
            cat_promos[cat_of[t["product_id"]]][t["promotion_id"]].add("product")
        else:
            cat_promos[t["category_id"]][t["promotion_id"]].add("category")
            for pid, cid in cat_of.items():
                if cid == t["category_id"]:
                    prod_promos[pid].add(t["promotion_id"])
    pairs: dict[str, set] = defaultdict(set)
    for r in rows["ingest_pairs"]:
        pairs[r["product_id"]].add(r["paired_product_id"])
        pairs[r["paired_product_id"]].add(r["product_id"])
    stores: dict[str, dict] = defaultdict(lambda: defaultdict(set))
    for s in rows["ingest_stores"]:
        for pid in s["product_ids"]:
            stores[brand_of[pid]][s["id"]].add(pid)
    return {
        "product_promotions": {pid: sorted((status(promo[x]), x) for x in v) for pid, v in prod_promos.items()},
        "category_promotions": {cid: sorted((status(promo[x]), x, tuple(sorted(sc))) for x, sc in v.items())
                                for cid, v in cat_promos.items()},
        "product_co_purchase": {pid: sorted(v) for pid, v in pairs.items()},
        "brand_stores": {bid: {s: sorted(p) for s, p in v.items()} for bid, v in stores.items()},
    }


@pytest.fixture(scope="module")
def age_store():
    store = AgeGraphStore(AGE_HOST, int(os.environ.get("AGE_TEST_PORT", "15432")), "postgres", "postgres",
                          "retail_graph_test", 10.0, password=os.environ.get("AGE_TEST_PASSWORD", ""))
    stmts = load_age_statements(PLATFORM)

    async def setup():
        await store.run(SQL_PREFIX + "SELECT ag_catalog.drop_graph('retail_graph_test', true) "
                        "WHERE EXISTS (SELECT 1 FROM ag_catalog.ag_graph WHERE name = 'retail_graph_test')")
        for s in load_age_ddl(PLATFORM, "retail_graph_test"):
            await store.run(s, {}, timeout=60)
        rows = load_graph_seed(SEED)
        for name in INGEST_ORDER:
            await store.run(stmts[name], {"rows": rows[name]}, timeout=60)
        return rows

    rows = arun(setup())
    yield store, stmts, rows
    arun(store.close())


@live
def test_live_ingest_counts_and_idempotency(age_store):
    store, stmts, rows = age_store

    async def counts():
        out = {}
        for label in ("Product", "Category", "Brand", "Promotion", "Store"):
            out[label] = (await store.run(f"MATCH (n:{label}) RETURN count(n) AS c"))[0]["c"]
        for rel in ("IN_CATEGORY", "OF_BRAND", "APPLIES_TO", "PAIRS_WITH", "STOCKS"):
            out[rel] = (await store.run(f"MATCH ()-[r:{rel}]->() RETURN count(r) AS c"))[0]["c"]
        return out

    first = arun(counts())
    assert first["Product"] == len(rows["ingest_products"]) and first["Store"] == len(rows["ingest_stores"])
    assert first["APPLIES_TO"] == len(rows["ingest_promotion_targets"])
    assert first["STOCKS"] == sum(len(s["product_ids"]) for s in rows["ingest_stores"])

    async def again():
        for name in INGEST_ORDER:
            await store.run(stmts[name], {"rows": rows[name]}, timeout=60)

    arun(again())
    assert arun(counts()) == first  # MERGE 멱등


@live
@pytest.mark.parametrize("today", ["2026-11-14", "2026-07-01", "2026-01-01"])
def test_live_templates_match_seed_semantics(age_store, today):
    store, stmts, rows = age_store
    exp = expected_from_seed(rows, today)
    at = f"{today}T12:00:00+09:00"

    async def run_all():
        got = {k: {} for k in exp}
        for pid in {r["id"] for r in rows["ingest_products"]}:
            r = await store.run(stmts["product_promotions"], {"pid": pid, "at": at})
            if r:
                got["product_promotions"][pid] = sorted((x["status"], x["object"]) for x in r)
                assert all(x["paths"] and x["starts_on"] and len(x["starts_on"]) == 10 for x in r)
            r = await store.run(stmts["product_co_purchase"], {"pid": pid})
            if r:
                got["product_co_purchase"][pid] = sorted(x["object"] for x in r)
        for cid in {r["id"] for r in rows["ingest_categories"]}:
            r = await store.run(stmts["category_promotions"], {"cid": cid, "at": at})
            if r:
                got["category_promotions"][cid] = sorted((x["status"], x["object"], tuple(sorted(x["scopes"]))) for x in r)
        for bid in {r["id"] for r in rows["ingest_brands"]}:
            r = await store.run(stmts["brand_stores"], {"bid": bid})
            if r:
                got["brand_stores"][bid] = {x["object"]: sorted(x["product_ids"]) for x in r}
        return got

    got = arun(run_all())
    for k in exp:
        assert got[k] == exp[k], k


@live
def test_live_direct_path_listed_first(age_store):
    """paths[0] 이 Fact.path 가 된다 — '모든' 직접 대상 쌍에서 직접 경로가 먼저(구조로 고정, R1). 반복해도 같다."""
    store, stmts, rows = age_store
    direct = {(t["product_id"], t["promotion_id"]) for t in rows["ingest_promotion_targets"] if t.get("product_id")}
    if not direct:
        pytest.skip("직접 대상 프로모션 없음")
    for pid, promo in sorted(direct):
        for _ in range(3):
            r = arun(store.run(stmts["product_promotions"], {"pid": pid, "at": "2026-11-14T12:00:00+09:00"}))
            row = next(x for x in r if x["object"] == promo)
            assert row["paths"][0][-1] == f"(Product {pid})" and len(row["paths"][0]) == 3, (pid, promo, row["paths"])
            json.dumps(row, ensure_ascii=False)  # 응답 직렬화 가능(agtype → 파이썬 기본형)
    cat_direct = {(t["category_id"], t["promotion_id"]) for t in rows["ingest_promotion_targets"] if t.get("category_id")}
    for cid, promo in sorted(cat_direct):
        r = arun(store.run(stmts["category_promotions"], {"cid": cid, "at": "2026-11-14T12:00:00+09:00"}))
        row = next(x for x in r if x["object"] == promo)
        assert len(row["paths"][0]) == 3 and row["paths"][0][-1].startswith("(Category "), row["paths"]


# ── 비superuser 권한 구조(Azure 와 같게): 관리자 = CREATEROLE·CREATEDB 만, 그래프 = 색인 역할 소유, 질의 = 읽기 ──

LP_HOST = os.environ.get("AGE_LP_HOST")
lp = pytest.mark.skipif(not LP_HOST, reason="AGE_LP_HOST 없음(shared_preload_libraries=age 컨테이너가 있을 때만)")
BOOTSTRAP = Path(__file__).resolve().parents[3] / "platform" / "azure" / "postgres-bootstrap.sql"


def bootstrap_grants(names: dict) -> list[str]:
    """postgres-bootstrap.sql 의 AGE-GRANTS 구간을 그대로 꺼내 psql 변수(:"x")만 바꾼다 — 운영 파일 자체를 시험한다."""
    text = BOOTSTRAP.read_text(encoding="utf-8")
    block = text.split("-- >>> AGE-GRANTS", 1)[1].split("\n", 1)[1].split("-- <<< AGE-GRANTS", 1)[0]  # 표시 줄 나머지는 버림
    block = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("--"))
    for k, v in names.items():
        block = block.replace(f':"{k}"', f'"{v}"')
    assert ':"' not in block
    return [s.strip() for s in block.split(";") if s.strip()]


@lp
def test_least_privilege_ingest_and_read():
    import psycopg

    pw = os.environ.get("AGE_TEST_PASSWORD", "")
    port = int(os.environ.get("AGE_LP_PORT", "15433"))
    names = {"retrieval_name": "id-retail-retrieval", "ingest_name": "id-retail-ingest",
             "chat_name": "id-retail-chat", "catalog_name": "id-retail-catalog"}

    def connect(user, db):
        return psycopg.connect(host=LP_HOST, port=port, user=user, password=pw, dbname=db, autocommit=True)

    with connect("postgres", "postgres") as c:  # 초기화(시험 환경 준비만 superuser)
        c.execute("DROP DATABASE IF EXISTS retail_lp WITH (FORCE)")
        for n in [*names.values(), "admin_sim"]:
            c.execute(f'DROP ROLE IF EXISTS "{n}"')
        c.execute("CREATE ROLE admin_sim LOGIN CREATEROLE CREATEDB NOSUPERUSER PASSWORD %s".replace("%s", "'" + pw + "'"))
        for n in names.values():
            c.execute(f'CREATE ROLE "{n}" LOGIN NOSUPERUSER PASSWORD ' + "'" + pw + "'")
    with connect("admin_sim", "postgres") as c:
        c.execute("CREATE DATABASE retail_lp")  # 관리자 소유 DB(bootstrap 과 같음)
    # Azure 는 허용 목록 덕분에 관리자가 확장을 만든다 — 여기서는 superuser 가 만들고 관리자에게 같은 권한을 넘긴다
    with connect("postgres", "retail_lp") as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS age")
        c.execute("GRANT USAGE ON SCHEMA ag_catalog TO admin_sim WITH GRANT OPTION")
        c.execute("GRANT ALL ON ag_catalog.ag_graph, ag_catalog.ag_label TO admin_sim WITH GRANT OPTION")
    with connect("admin_sim", "retail_lp") as c:  # 운영 bootstrap 의 AGE-GRANTS 구간 그대로(관리자 = 비superuser)
        for g in bootstrap_grants(names):
            c.execute(g.replace("DATABASE retail ", "DATABASE retail_lp "))

    def store(user):
        return AgeGraphStore(LP_HOST, port, "retail_lp", user, "retail_graph", 15.0, password=pw)

    rows = load_graph_seed(SEED)
    stmts = load_age_statements(PLATFORM)
    ing, rd = store(names["ingest_name"]), store(names["retrieval_name"])

    async def ingest():
        for s in load_age_ddl(PLATFORM, "retail_graph", names["retrieval_name"]):
            await ing.run(s, {}, timeout=60)
        for n in INGEST_ORDER:
            await ing.run(stmts[n], {"rows": rows[n]}, timeout=60)

    arun(ingest())
    exp = expected_from_seed(rows, "2026-11-14")
    for pid, objs in list(exp["product_co_purchase"].items())[:3]:
        got = arun(rd.run(stmts["product_co_purchase"], {"pid": pid}))
        assert sorted(x["object"] for x in got) == objs
    for pid, facts in list(exp["product_promotions"].items())[:3]:
        got = arun(rd.run(stmts["product_promotions"], {"pid": pid, "at": "2026-11-14T12:00:00+09:00"}))
        assert sorted((x["status"], x["object"]) for x in got) == facts
    with pytest.raises(Exception) as e:  # 질의 역할은 쓰지 못한다
        arun(rd.run(stmts["ingest_brands"], {"rows": [{"id": "B-X", "name": "x"}]}))
    assert "permission" in str(e.value).lower() or "denied" in str(e.value).lower(), str(e.value)
    arun(ing.close())
    arun(rd.close())
