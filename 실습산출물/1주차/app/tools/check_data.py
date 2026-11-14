"""W1-P3-02 데이터 설계 산출물 검사.

검사
  J  JSON 파싱: app/data/seed/*.json, app/platform/data/*.json
  N  시드 개수 = 맥락 규모(상품 30·카테고리 6·브랜드 5·프로모션 6·매장 3·정책 8·FAQ 20·톤 가이드 1)
  R  참조 무결성(카테고리·브랜드·프로모션 대상·함께 구매·매장 취급·FAQ 관련 정책)
  S  시나리오 성립: S2 다중 홉(카테고리 경유로만 적용되는 상품), 진행 중·종료·시작 전 프로모션, 채널 online·store,
     S1 대표 질문 3개에 맞는 상품, S4 브랜드 가이드(금지 표현·채널 길이)
  P  개인정보 패턴 없음(전화번호·이메일·주민등록번호·카드번호)
  Q  SQL 문법(pglast 파서) — 실제 적용은 별도 Docker 시험
  C  계약 일치: catalog.yaml·chat.yaml 스키마 속성 ↔ V1 컬럼, ES·Qdrant·Neo4j 필수 항목
옵션: --root <산출물 루트>  --inserts <파일>  (시드 INSERT SQL 생성: Docker 시험에서 제약 검증용)
사용: uv run --with pyyaml --with pglast app/tools/check_data.py
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import yaml

EXPECTED = {"products.json": 30, "categories.json": 6, "brands.json": 5, "promotions.json": 6,
            "stores.json": 3, "policy_docs.json": 8, "faqs.json": 20, "brand_guide.json": 1}
TODAY = dt.date(2026, 11, 14)  # 시드 기준일(KST)
PII = {
    "전화번호": re.compile(r"01[016789]-?\d{3,4}-?\d{4}"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "주민등록번호": re.compile(r"\d{6}-[1-4]\d{6}"),
    "카드번호": re.compile(r"\d{4}-\d{4}-\d{4}-\d{4}"),
}
REL_TYPES = ["IN_CATEGORY", "OF_BRAND", "APPLIES_TO", "PAIRS_WITH", "STOCKS"]
LABELS = ["Product", "Category", "Brand", "Promotion", "Store"]


def sql_columns(sql: str) -> dict[str, set[str]]:
    out = {}
    for m in re.finditer(r"CREATE TABLE (\w+)\.(\w+) \((.*?)\n\);", sql, re.S):
        cols = set()
        for line in m.group(3).splitlines():
            w = line.strip().split()
            if w and re.fullmatch(r"[a-z_]+", w[0]) and w[0] not in ("primary", "check", "unique", "foreign"):
                cols.add(w[0])
        out[f"{m.group(1)}.{m.group(2)}"] = cols
    return out


def sql_literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "ARRAY[" + ",".join(sql_literal(x) for x in v) + "]::text[]" if v else "'{}'::text[]"
    return "'" + str(v).replace("'", "''") + "'"


def inserts(seed: dict) -> str:
    L = ["BEGIN;"]
    ins = lambda t, cols, rows: L.extend(
        f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join(sql_literal(r[c]) for c in cols)});" for r in rows)
    ins("catalog.category", ["id", "name", "parent_id"], seed["categories.json"])
    ins("catalog.brand", ["id", "name", "description"], seed["brands.json"])
    ins("catalog.product", ["id", "name", "description", "price", "category_id", "brand_id", "material", "colors", "tags", "image_url"], seed["products.json"])
    for p in seed["products.json"]:
        for q in p["pairs_with"]:
            L.append(f"INSERT INTO catalog.product_pair (product_id, paired_product_id) VALUES ({sql_literal(p['id'])},{sql_literal(q)});")
    ins("catalog.promotion", ["id", "name", "discount_type", "discount_value", "starts_on", "ends_on", "channel", "stackable", "conditions"], seed["promotions.json"])
    for pr in seed["promotions.json"]:
        for pid in pr["product_ids"]:
            L.append(f"INSERT INTO catalog.promotion_product (promotion_id, product_id) VALUES ({sql_literal(pr['id'])},{sql_literal(pid)});")
        for cid in pr["category_ids"]:
            L.append(f"INSERT INTO catalog.promotion_product (promotion_id, category_id) VALUES ({sql_literal(pr['id'])},{sql_literal(cid)});")
    ins("catalog.store", ["id", "name", "region"], seed["stores.json"])
    for s in seed["stores.json"]:
        for pid in s["product_ids"]:
            L.append(f"INSERT INTO catalog.store_product (store_id, product_id) VALUES ({sql_literal(s['id'])},{sql_literal(pid)});")
    docs = [dict(d, clause_count=len(d.get("clauses", []))) for d in seed["policy_docs.json"]] + [dict(seed["brand_guide.json"], clause_count=0)]
    ins("catalog.policy_doc", ["id", "title", "doc_type", "valid_from", "source", "clause_count", "tags"], docs)
    L.append("COMMIT;")
    return "\n".join(L) + "\n"


def main(argv: list[str]) -> int:
    root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else Path(__file__).resolve().parents[2]
    seed_dir, plat = root / "app" / "data" / "seed", root / "app" / "platform" / "data"
    C: list[tuple[str, str, bool, str]] = []

    # J
    parsed, bad = {}, []
    for p in sorted(list(seed_dir.glob("*.json")) + list(plat.glob("*.json"))):
        try:
            parsed[p.name] = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            bad.append(f"{p.name}:{e}")
    C.append(("J1 JSON 파싱", "전부 성공", not bad and len(parsed) == 10, f"{len(parsed)}개 " + (",".join(bad) or "OK")))
    seed = {k: v for k, v in parsed.items() if k in EXPECTED}

    # N
    counts = {k: (len(v) if isinstance(v, list) else 1) for k, v in seed.items()}
    nbad = [f"{k}={counts.get(k)}≠{n}" for k, n in EXPECTED.items() if counts.get(k) != n]
    C.append(("N1 시드 개수 = 맥락 규모", "8종 일치", not nbad, ",".join(nbad) or ", ".join(f"{k.split('.')[0]} {v}" for k, v in counts.items())))
    if nbad or bad:
        return report(C)

    cats = {c["id"] for c in seed["categories.json"]}
    brands = {b["id"] for b in seed["brands.json"]}
    prods = {p["id"]: p for p in seed["products.json"]}
    pols = {d["id"] for d in seed["policy_docs.json"]}

    # R
    r = []
    ids = [x["id"] for k in EXPECTED for x in (seed[k] if isinstance(seed[k], list) else [seed[k]])]
    r += [f"중복ID {i}" for i in {i for i in ids if ids.count(i) > 1}]
    r += [f"{p['id']}.category" for p in prods.values() if p["category_id"] not in cats]
    r += [f"{p['id']}.brand" for p in prods.values() if p["brand_id"] not in brands]
    r += [f"{p['id']}.pairs→{q}" for p in prods.values() for q in p["pairs_with"] if q not in prods or q == p["id"]]
    for pr in seed["promotions.json"]:
        r += [f"{pr['id']}→{t}" for t in pr["product_ids"] if t not in prods]
        r += [f"{pr['id']}→{t}" for t in pr["category_ids"] if t not in cats]
        if not pr["product_ids"] and not pr["category_ids"]:
            r.append(f"{pr['id']} 대상 없음")
    r += [f"{s['id']}→{t}" for s in seed["stores.json"] for t in s["product_ids"] if t not in prods]
    r += [f"{f['id']}→{t}" for f in seed["faqs.json"] for t in f["related_policy_ids"] if t not in pols]
    C.append(("R1 참조 무결성·ID 중복", "위반 0", not r, ",".join(r) or "0"))

    # S
    s_bad = []
    def active(pr):
        return dt.date.fromisoformat(pr["starts_on"]) <= TODAY <= dt.date.fromisoformat(pr["ends_on"])
    act = [pr for pr in seed["promotions.json"] if active(pr)]
    expired = [pr["id"] for pr in seed["promotions.json"] if dt.date.fromisoformat(pr["ends_on"]) < TODAY]
    future = [pr["id"] for pr in seed["promotions.json"] if dt.date.fromisoformat(pr["starts_on"]) > TODAY]
    if not expired: s_bad.append("종료 프로모션 없음")
    if not future: s_bad.append("시작 전 프로모션 없음")
    if not {"online", "store"} <= {pr["channel"] for pr in act}: s_bad.append("진행 중 online·store 채널 부족")
    via_cat_only = sorted(p for p, v in prods.items()
                          if any(v["category_id"] in pr["category_ids"] for pr in act)
                          and not any(p in pr["product_ids"] for pr in act))
    if len(via_cat_only) < 3: s_bad.append(f"카테고리 경유 전용 상품 {len(via_cat_only)}")
    p1023 = [pr["id"] for pr in seed["promotions.json"] if "P-1023" in pr["product_ids"] or prods["P-1023"]["category_id"] in pr["category_ids"]]
    if not (set(p1023) & {pr["id"] for pr in act}) or not (set(p1023) & set(expired)):
        s_bad.append("P-1023 진행 중+종료 프로모션 동시 연결 아님")
    linen = [p for p, v in prods.items() if v["category_id"] == "C-SHIRT" and "린넨" in v["material"] and v["price"] <= 50000]
    rug = [p for p, v in prods.items() if v["category_id"] == "C-RUG" and "세탁 가능" in v["tags"] and "밝은 색" in v["tags"]]
    bed = [p for p, v in prods.items() if v["category_id"] == "C-BEDDING" and 100000 <= v["price"] < 200000 and "세트" in v["tags"]]
    if len(linen) < 2: s_bad.append(f"S1 린넨 셔츠≤5만 {len(linen)}")
    if not rug: s_bad.append("S1 세탁 가능 밝은 러그 없음")
    if not bed: s_bad.append("S1 10만 원대 침구 세트 없음")
    bg = seed["brand_guide.json"]
    if len(bg.get("forbidden_expressions", [])) < 3: s_bad.append("금지 표현 < 3")
    if bg.get("channels", {}).get("web_banner", {}).get("max_chars") != 30: s_bad.append("배너 30자 아님")
    stores_with = [s["id"] for s in seed["stores.json"] if "P-1023" in s["product_ids"]]
    if len(stores_with) < 1: s_bad.append("P-1023 취급 매장 없음")
    C.append(("S1 시나리오 성립(S1·S2·S4 데이터)", "위반 0", not s_bad,
              ", ".join(s_bad) or f"진행 {len(act)}·종료 {expired}·시작 전 {future}, 카테고리 경유 전용 {len(via_cat_only)}개, 린넨≤5만 {linen}, 러그 {rug}, 침구 {bed}"))

    # P
    blob = json.dumps(seed, ensure_ascii=False)
    hits = [f"{k}:{m.group(0)}" for k, rx in PII.items() for m in rx.finditer(blob)]
    C.append(("P1 개인정보 패턴 없음", "0건", not hits, ",".join(hits[:5]) or "0건"))

    # Q
    cat_sql = (root / "app/services/catalog-service/src/main/resources/db/migration/V1__init.sql").read_text(encoding="utf-8")
    chat_sql = (root / "app/services/chat-service/src/main/resources/db/migration/V1__init.sql").read_text(encoding="utf-8")
    q_bad = []
    try:
        import pglast
        for name, sql in (("catalog", cat_sql), ("chat", chat_sql)):
            try:
                pglast.parse_sql(sql)
            except Exception as e:  # noqa: BLE001
                q_bad.append(f"{name}:{str(e)[:120]}")
        q_val = f"pglast {pglast.__version__}"
    except ImportError:
        q_bad.append("pglast 없음")
        q_val = ""
    C.append(("Q1 SQL 문법(pglast)", "catalog·chat 파싱 성공", not q_bad, ",".join(q_bad) or q_val))
    cols = {**sql_columns(cat_sql), **sql_columns(chat_sql)}
    want_tables = ["catalog.product", "catalog.category", "catalog.brand", "catalog.promotion", "catalog.promotion_product",
                   "catalog.store", "catalog.policy_doc", "chat.conversation", "chat.message", "chat.feedback"]
    miss_t = [t for t in want_tables if t not in cols]
    C.append(("Q2 요구 테이블 10개", "모두 있음", not miss_t, ",".join(miss_t) or f"{len(cols)}개 테이블({len(cols) - 10}개 추가: store_product·product_pair)"))

    # C
    c_bad = []
    api = root / "P3_설계" / "api"
    cat_api = yaml.safe_load((api / "catalog.yaml").read_text(encoding="utf-8"))["components"]["schemas"]
    chat_api = yaml.safe_load((api / "chat.yaml").read_text(encoding="utf-8"))["components"]["schemas"]
    derived = {  # API 속성 중 다른 테이블·계산으로 채우는 것
        "Product": set(), "Promotion": {"product_ids", "category_ids", "active"}, "Store": {"product_ids"},
        "PolicyDoc": set(), "Category": set(), "Conversation": set(), "Message": {"rating"}, "Feedback": set(),
    }
    table_of = {"Product": "catalog.product", "Promotion": "catalog.promotion", "Store": "catalog.store", "PolicyDoc": "catalog.policy_doc",
                "Category": "catalog.category", "Conversation": "chat.conversation", "Message": "chat.message", "Feedback": "chat.feedback"}
    for sch, tbl in table_of.items():
        props = set((cat_api.get(sch) or chat_api.get(sch))["properties"])
        lack = props - cols.get(tbl, set()) - derived[sch]
        if lack:
            c_bad.append(f"{sch}→{tbl} 컬럼 없음 {sorted(lack)}")
    es = parsed["es-index-kb.json"]
    props = es["mappings"]["properties"]
    for f in ("doc_id", "title", "body", "doc_type", "source", "valid_from", "tags"):
        if f not in props: c_bad.append(f"ES {f}")
    for f in ("title", "body"):
        an = props.get(f, {}).get("analyzer")
        if an not in es["settings"]["analysis"]["analyzer"]: c_bad.append(f"ES {f} analyzer")
    if es["settings"]["analysis"]["tokenizer"][es["settings"]["analysis"]["analyzer"]["ko_text"]["tokenizer"]]["type"] != "nori_tokenizer":
        c_bad.append("ES nori 아님")
    if "kb" not in es.get("aliases", {}): c_bad.append("ES 별칭 kb")
    qd = parsed["qdrant-kb.json"]
    if qd["collection"]["vectors"] != {"size": 1024, "distance": "Cosine"}: c_bad.append("Qdrant 1024·Cosine")
    if qd["alias"]["actions"][0]["create_alias"] != {"collection_name": "kb_v1", "alias_name": "kb"}: c_bad.append("Qdrant 별칭")
    valid_schema = {"keyword", "integer", "float", "bool", "geo", "datetime", "text", "uuid"}
    c_bad += [f"Qdrant index {i['field_name']}" for i in qd["payload_indexes"] if i["field_schema"] not in valid_schema]
    cy = (plat / "neo4j-schema.cypher").read_text(encoding="utf-8")
    for lab in LABELS:
        if not re.search(rf"^CREATE CONSTRAINT \w+ IF NOT EXISTS\nFOR \(n:{lab}\) REQUIRE n\.id IS UNIQUE;", cy, re.M):
            c_bad.append(f"Neo4j 제약 {lab}")
    c_bad += [f"Neo4j 관계 {t}" for t in REL_TYPES if f":{t}]" not in cy]
    retr = yaml.safe_load((api / "retrieval.yaml").read_text(encoding="utf-8"))["components"]["schemas"]["DocType"]["enum"]
    seed_types = {"policy", "faq", "brand_guide", "product"}
    if set(retr) != seed_types: c_bad.append(f"retrieval DocType {retr}≠{sorted(seed_types)}")
    C.append(("C1 계약 일치(API↔컬럼, ES·Qdrant·Neo4j, doc_type)", "위반 0", not c_bad, "; ".join(c_bad) or "OK"))

    if "--inserts" in argv:
        Path(argv[argv.index("--inserts") + 1]).write_text(inserts(seed), encoding="utf-8")
    return report(C)


def report(C) -> int:
    ok = all(c[2] for c in C)
    print("# check_data — W1-P3-02\n\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for n, c, p, v in C:
        print(f"| {n} | {c} | {'PASS' if p else 'FAIL'} | {v[:220]} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
