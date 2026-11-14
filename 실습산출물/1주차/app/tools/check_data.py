"""W1-P3-02 데이터 설계 산출물 검사.

검사
  J1 JSON 파싱: app/data/seed/*.json, app/platform/data/*.json
  N1 시드 개수 = 맥락 규모(상품 30·카테고리 6·브랜드 5·프로모션 6·매장 3·정책 8·FAQ 20·톤 가이드 1)
  R1 참조 무결성(카테고리·브랜드·프로모션 대상·함께 구매·매장 취급·FAQ 관련 정책), 카테고리 group_name 값
  S1 시나리오 성립(기준일 --today): 진행 중·종료·시작 전 프로모션, 채널 online·store, S2 다중 홉,
     S1 대표 상품 ID 고정(린넨≤5만 P-1003·P-1021·P-1023 / 러그 P-1028 / 침구 P-1024·P-1027),
     P-1023 가격 45,000(S4·웹 목업 계약), "리빙" = group_name 리빙(C-BEDDING·C-RUG), S4 브랜드 가이드
  P1 개인정보 6종 패턴 없음(정본: 전화번호·이메일·주민등록번호·카드번호·주소·주문번호)
  F1 FAQ 답의 수치(원·일·영업일·개월) ⊂ related_policy_ids 정책 조항의 수치
  Q1 SQL 문법(pglast 파서) — 실제 적용은 별도 Docker 시험(test-sql.ps1)
  Q2 요구 테이블 10개
  C1 API 스키마 속성 ⊂ V1 컬럼(파생 속성 제외)
  C2 API enum = SQL CHECK IN 값(intent·role·rating·user_type·channel·discount_type·doc_type)
  C3 API 타입 ↔ SQL 컬럼 타입(integer→INTEGER 등)
  C4 검색 인덱스: ES 본문 그대로 PUT 가능(최상위 키), 필드 타입, nori·사용자 사전, 별칭 / Qdrant 차원·별칭·인덱스·payload 필드 이름(ES와 같음)
  C5 그래프: 고유 제약 5, 관계 5종이 주석이 아닌 실제 MERGE 문에 있음, 조회 템플릿 4종(= retrieval.yaml template enum)
옵션: --root <산출물 루트>  --today YYYY-MM-DD(기본 2026-11-14, 시드 기준일·고정 시계)  --inserts <파일>(시드 INSERT SQL 생성)
사용: uv run --with pyyaml --with pglast app/tools/check_data.py [--today 2026-11-14]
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
DEFAULT_TODAY = "2026-11-14"  # 시드 기준일(KST) = 데모·테스트 고정 시계(설계서 §5.3)
PII = {
    "전화번호": re.compile(r"01[016789]-?\d{3,4}-?\d{4}"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "주민등록번호": re.compile(r"\d{6}-[1-4]\d{6}"),
    "카드번호": re.compile(r"\d{4}-\d{4}-\d{4}-\d{4}"),
    # 도로명(…로/…길 + 건물번호) 또는 동·호. 금액("…로 3,000원")과 구별하려고 숫자 뒤 쉼표·%·~ 는 제외
    "주소": re.compile(r"[가-힣0-9]{1,20}(?:로|길) ?\d{1,4}(?:-\d{1,4})?(?![\d,~%])|\d{1,4}동 ?\d{1,4}호"),
    # "주문번호 20261114-000123" / "주문번호: ORD-…" 또는 날짜형 주문번호 단독
    "주문번호": re.compile(r"주문 ?번호\s*[:#]?\s*[A-Za-z0-9][A-Za-z0-9-]{5,}|\b20\d{6}-\d{4,}\b"),
}
NUM = re.compile(r"\d[\d,]*(?:~\d[\d,]*)?(?:원|영업일|개월|일)")
REL_TYPES = ["IN_CATEGORY", "OF_BRAND", "APPLIES_TO", "PAIRS_WITH", "STOCKS"]
LABELS = ["Product", "Category", "Brand", "Promotion", "Store"]
# 기준일(고정 시계) 상태 — S2 시나리오(리빙 쿠폰 중복 11B·11C, 2홉 11A, P-1023 진행 11D+종료 07, 시작 전 12)가 모두 성립하는 상태
EXPECTED_STATE = {"active": ["PR-2026-11A", "PR-2026-11B", "PR-2026-11C", "PR-2026-11D"], "ended": ["PR-2026-07"], "upcoming": ["PR-2026-12"]}
S1_FIXED = {"linen": ["P-1003", "P-1021", "P-1023"], "rug": ["P-1028"], "bed": ["P-1024", "P-1027"]}
ES_TYPES = {"doc_id": "keyword", "chunk_id": "keyword", "title": "text", "body": "text", "doc_type": "keyword",
            "source": "keyword", "valid_from": "date", "tags": "keyword", "clause_no": "keyword", "product_id": "keyword"}
ES_DICT_REQUIRED = ["린넨", "차렵이불", "극세사", "워셔블", "청약철회", "도서산간", "슬랙스", "원피스"]
# (API 파일, 스키마, 속성 또는 None=스키마 자체가 enum) → (테이블, 컬럼)
ENUM_MAP = [
    ("chat.yaml", "Intent", None, "chat.message", "intent"),
    ("chat.yaml", "Message", "role", "chat.message", "role"),
    ("chat.yaml", "Message", "rating", "chat.feedback", "rating"),
    ("chat.yaml", "UserType", None, "chat.conversation", "user_type"),
    ("catalog.yaml", "Promotion", "channel", "catalog.promotion", "channel"),
    ("catalog.yaml", "Promotion", "discount_type", "catalog.promotion", "discount_type"),
    ("catalog.yaml", "DocType", None, "catalog.policy_doc", "doc_type"),
]
TABLE_OF = {"Product": "catalog.product", "Promotion": "catalog.promotion", "Store": "catalog.store", "PolicyDoc": "catalog.policy_doc",
            "Category": "catalog.category", "Conversation": "chat.conversation", "Message": "chat.message", "Feedback": "chat.feedback"}
DERIVED = {  # API 속성 중 다른 테이블·계산으로 채우는 것
    "Product": set(), "Promotion": {"product_ids", "category_ids", "active"}, "Store": {"product_ids"},
    "PolicyDoc": set(), "Category": set(), "Conversation": set(), "Message": {"rating"}, "Feedback": set(),
}


def sql_tables(sql: str) -> dict[str, dict[str, str]]:
    """{schema.table: {column: 'TYPE ...줄 나머지'}}"""
    out = {}
    for m in re.finditer(r"CREATE TABLE (\w+)\.(\w+) \((.*?)\n\);", sql, re.S):
        cols = {}
        for line in m.group(3).splitlines():
            code = line.split("--")[0].strip()
            w = code.split()
            if len(w) >= 2 and re.fullmatch(r"[a-z_]+", w[0]) and w[0] not in ("primary", "check", "unique", "foreign", "constraint"):
                cols[w[0]] = code[len(w[0]):].strip()
        out[f"{m.group(1)}.{m.group(2)}"] = cols
    return out


def sql_columns(sql: str) -> dict[str, set[str]]:
    return {t: set(c) for t, c in sql_tables(sql).items()}


def sql_enum(defn: str, col: str) -> set[str] | None:
    m = re.search(rf"CHECK \({col} IN \(([^)]*)\)\)", defn)
    return set(re.findall(r"'([^']*)'", m.group(1))) if m else None


def sql_type(defn: str) -> str:
    m = re.match(r"([A-Za-z]+)(?:\(\d+\))?(\[\])?", defn)
    return (m.group(1) + (m.group(2) or "")).upper() if m else defn.split()[0].upper()


def api_allowed_types(schema: dict, comps: dict) -> set[str] | None:
    if "$ref" in schema:
        schema = comps[schema["$ref"].split("/")[-1]]
    t, fmt = schema.get("type"), schema.get("format")
    if t == "integer":
        return {"INTEGER", "BIGINT", "SMALLINT"}
    if t == "boolean":
        return {"BOOLEAN"}
    if t == "string":
        return {"DATE"} if fmt == "date" else {"TIMESTAMPTZ"} if fmt == "date-time" else {"VARCHAR", "TEXT", "UUID"}
    if t == "array":
        it = schema.get("items", {})
        if "$ref" in it or it.get("type") == "object":
            return {"JSONB"}
        return {"TEXT[]", "VARCHAR[]"}
    if t == "object":
        return {"JSONB"}
    return None


def cypher_code(text: str) -> str:
    """주석(// …)을 뺀 실행 코드만."""
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


def cypher_statements(text: str) -> dict[str, str]:
    """'// @name x' 다음부터 ';' 까지 = 문장 x(주석 제거)."""
    out = {}
    for m in re.finditer(r"^// @name (\w+)\n(.*?;)", text, re.S | re.M):
        out[m.group(1)] = cypher_code(m.group(2)).strip()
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
    ins("catalog.category", ["id", "name", "group_name", "parent_id"], seed["categories.json"])
    ins("catalog.brand", ["id", "name", "description"], seed["brands.json"])
    ins("catalog.product", ["id", "name", "description", "price", "category_id", "brand_id", "material", "materials", "colors", "tags", "image_url"], seed["products.json"])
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


def promo_state(promos: list[dict], today: dt.date) -> dict[str, list[str]]:
    st = {"active": [], "ended": [], "upcoming": []}
    for pr in promos:
        s, e = dt.date.fromisoformat(pr["starts_on"]), dt.date.fromisoformat(pr["ends_on"])
        st["upcoming" if today < s else "ended" if today > e else "active"].append(pr["id"])
    return st


def main(argv: list[str]) -> int:
    root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else Path(__file__).resolve().parents[2]
    today = dt.date.fromisoformat(argv[argv.index("--today") + 1] if "--today" in argv else DEFAULT_TODAY)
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
        return report(C, today)

    cats = {c["id"]: c for c in seed["categories.json"]}
    brands = {b["id"] for b in seed["brands.json"]}
    prods = {p["id"]: p for p in seed["products.json"]}
    pol_docs = {d["id"]: d for d in seed["policy_docs.json"]}

    # R
    r = []
    ids = [x["id"] for k in EXPECTED for x in (seed[k] if isinstance(seed[k], list) else [seed[k]])]
    r += [f"중복ID {i}" for i in {i for i in ids if ids.count(i) > 1}]
    r += [f"{c['id']}.group_name={c.get('group_name')}" for c in cats.values() if c.get("group_name") not in ("의류", "리빙")]
    r += [f"{c['id']}.parent=자기자신" for c in cats.values() if c.get("parent_id") == c["id"]]
    r += [f"{p['id']}.category" for p in prods.values() if p["category_id"] not in cats]
    r += [f"{p['id']}.brand" for p in prods.values() if p["brand_id"] not in brands]
    r += [f"{p['id']}.pairs→{q}" for p in prods.values() for q in p["pairs_with"] if q not in prods or q == p["id"]]
    for pr in seed["promotions.json"]:
        r += [f"{pr['id']}→{t}" for t in pr["product_ids"] if t not in prods]
        r += [f"{pr['id']}→{t}" for t in pr["category_ids"] if t not in cats]
        if not pr["product_ids"] and not pr["category_ids"]:
            r.append(f"{pr['id']} 대상 없음")
    r += [f"{s['id']}→{t}" for s in seed["stores.json"] for t in s["product_ids"] if t not in prods]
    r += [f"{f['id']}→{t}" for f in seed["faqs.json"] for t in f["related_policy_ids"] if t not in pol_docs]
    C.append(("R1 참조 무결성·ID 중복·group_name", "위반 0", not r, ",".join(r) or "0"))

    # S
    s_bad = []
    st = promo_state(seed["promotions.json"], today)
    act = [pr for pr in seed["promotions.json"] if pr["id"] in st["active"]]
    window = [d for d in (dt.date(2026, 1, 1) + dt.timedelta(n) for n in range(400)) if promo_state(seed["promotions.json"], d) == EXPECTED_STATE]
    win_txt = f"{window[0]}~{window[-1]}" if window else "없음"
    if st != EXPECTED_STATE: s_bad.append(f"기준일 {today} 상태가 시나리오 기준 상태와 다름(시드 유효 기간 {win_txt})")
    if not st["ended"]: s_bad.append("종료 프로모션 없음")
    if not st["upcoming"]: s_bad.append("시작 전 프로모션 없음")
    if not {"online", "store"} <= {pr["channel"] for pr in act}: s_bad.append("진행 중 online·store 채널 부족")
    via_cat_only = sorted(p for p, v in prods.items()
                          if any(v["category_id"] in pr["category_ids"] for pr in act)
                          and not any(p in pr["product_ids"] for pr in act))
    if len(via_cat_only) < 3: s_bad.append(f"카테고리 경유 전용 상품 {len(via_cat_only)}")
    p1023 = [pr["id"] for pr in seed["promotions.json"] if "P-1023" in pr["product_ids"] or prods["P-1023"]["category_id"] in pr["category_ids"]]
    if not (set(p1023) & set(st["active"])) or not (set(p1023) & set(st["ended"])):
        s_bad.append("P-1023 진행 중+종료 프로모션 동시 연결 아님")
    if prods["P-1023"]["price"] != 45000: s_bad.append(f"P-1023 가격 {prods['P-1023']['price']}≠45000(S4·웹 계약)")
    linen = sorted(p for p, v in prods.items() if v["category_id"] == "C-SHIRT" and "린넨" in v.get("materials", []) and v["price"] <= 50000)
    rug = sorted(p for p, v in prods.items() if v["category_id"] == "C-RUG" and "세탁 가능" in v["tags"] and "밝은 색" in v["tags"])
    bed = sorted(p for p, v in prods.items() if v["category_id"] == "C-BEDDING" and 100000 <= v["price"] < 200000 and "세트" in v["tags"])
    for k, got in (("linen", linen), ("rug", rug), ("bed", bed)):
        if got != S1_FIXED[k]: s_bad.append(f"S1 {k} {got}≠{S1_FIXED[k]}")
    living = sorted(c for c, v in cats.items() if v.get("group_name") == "리빙")
    if living != ["C-BEDDING", "C-RUG"]: s_bad.append(f"리빙 그룹 {living}≠[C-BEDDING, C-RUG]")
    bg = seed["brand_guide.json"]
    if len(bg.get("forbidden_expressions", [])) < 3: s_bad.append("금지 표현 < 3")
    if bg.get("channels", {}).get("web_banner", {}).get("max_chars") != 30: s_bad.append("배너 30자 아님")
    if not [s["id"] for s in seed["stores.json"] if "P-1023" in s["product_ids"]]: s_bad.append("P-1023 취급 매장 없음")
    C.append((f"S1 시나리오 성립(기준일 {today})", "위반 0", not s_bad,
              ", ".join(s_bad) or f"유효 기간 {win_txt}, 진행 {st['active']}·종료 {st['ended']}·시작 전 {st['upcoming']}, 카테고리 경유 전용 {len(via_cat_only)}개, "
                                  f"린넨≤5만 {linen}, 러그 {rug}, 침구 {bed}, 리빙 {living}, P-1023 45000"))

    # P
    blob = json.dumps(seed, ensure_ascii=False)
    hits = [f"{k}:{m.group(0)}" for k, rx in PII.items() for m in rx.finditer(blob)]
    C.append(("P1 개인정보 6종 패턴 없음", "0건", not hits, ",".join(hits[:5]) or f"0건({'·'.join(PII)})"))

    # F — FAQ 수치 ⊂ 관련 정책 조항 수치
    f_bad = []
    for f in seed["faqs.json"]:
        pol_nums = {n for pid in f["related_policy_ids"] if pid in pol_docs for c in pol_docs[pid]["clauses"] for n in NUM.findall(c["text"])}
        extra = sorted(set(NUM.findall(f["answer"])) - pol_nums)
        if extra: f_bad.append(f"{f['id']}:{extra}")
    C.append(("F1 FAQ 수치 ⊂ 관련 정책 조항", "위반 0", not f_bad, ",".join(f_bad) or "20건 모두 포함"))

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
    tables = {**sql_tables(cat_sql), **sql_tables(chat_sql)}
    cols = {t: set(c) for t, c in tables.items()}
    want_tables = ["catalog.product", "catalog.category", "catalog.brand", "catalog.promotion", "catalog.promotion_product",
                   "catalog.store", "catalog.policy_doc", "chat.conversation", "chat.message", "chat.feedback"]
    miss_t = [t for t in want_tables if t not in cols]
    C.append(("Q2 요구 테이블 10개", "모두 있음", not miss_t, ",".join(miss_t) or f"{len(cols)}개 테이블({len(cols) - 10}개 추가: store_product·product_pair)"))

    api = root / "P3_설계" / "api"
    specs = {f: yaml.safe_load((api / f).read_text(encoding="utf-8"))["components"]["schemas"] for f in ("catalog.yaml", "chat.yaml", "retrieval.yaml")}

    # C1
    c1 = []
    for sch, tbl in TABLE_OF.items():
        props = set((specs["catalog.yaml"].get(sch) or specs["chat.yaml"].get(sch))["properties"])
        lack = props - cols.get(tbl, set()) - DERIVED[sch]
        if lack: c1.append(f"{sch}→{tbl} 컬럼 없음 {sorted(lack)}")
    C.append(("C1 API 속성 ⊂ 컬럼", "위반 0", not c1, "; ".join(c1) or "OK"))

    # C2 enum ↔ CHECK
    c2, c2_ok = [], []
    for f, sch, prop, tbl, col in ENUM_MAP:
        node = specs[f][sch] if prop is None else specs[f][sch]["properties"][prop]
        if "$ref" in node: node = specs[f][node["$ref"].split("/")[-1]]
        want = set(node.get("enum", []))
        got = sql_enum(tables.get(tbl, {}).get(col, ""), col)
        if got is None: c2.append(f"{tbl}.{col} CHECK IN 없음")
        elif got != want: c2.append(f"{tbl}.{col} {sorted(got)}≠API {sorted(want)}")
        else: c2_ok.append(col)
    C.append(("C2 API enum = SQL CHECK", "7개 일치", not c2, "; ".join(c2) or "일치: " + ",".join(c2_ok)))

    # C3 타입
    c3, n3 = [], 0
    for sch, tbl in TABLE_OF.items():
        f = "catalog.yaml" if sch in specs["catalog.yaml"] else "chat.yaml"
        for prop, ps in specs[f][sch]["properties"].items():
            if prop not in tables.get(tbl, {}): continue
            allowed = api_allowed_types(ps, specs[f])
            got = sql_type(tables[tbl][prop])
            n3 += 1
            if allowed is not None and got not in allowed:
                c3.append(f"{tbl}.{prop} {got}∉{sorted(allowed)}")
    C.append(("C3 API 타입 ↔ SQL 타입", "위반 0", not c3, "; ".join(c3) or f"{n3}개 컬럼 일치"))

    # C4 검색 인덱스
    c4 = []
    es = parsed["es-index-kb.json"]
    if set(es) - {"settings", "mappings", "aliases"}: c4.append(f"ES 최상위 키 {sorted(set(es) - {'settings', 'mappings', 'aliases'})}(PUT 400)")
    props = es.get("mappings", {}).get("properties", {})
    for fld, typ in ES_TYPES.items():
        if props.get(fld, {}).get("type") != typ: c4.append(f"ES {fld} type={props.get(fld, {}).get('type')}≠{typ}")
    ana = es["settings"]["analysis"]
    for fld in ("title", "body"):
        if props.get(fld, {}).get("analyzer") not in ana["analyzer"]: c4.append(f"ES {fld} analyzer")
    tok = ana["tokenizer"].get(ana["analyzer"].get("ko_text", {}).get("tokenizer"), {})
    if tok.get("type") != "nori_tokenizer": c4.append("ES nori 아님")
    dict_words = {rule.split()[0] for rule in tok.get("user_dictionary_rules", [])}
    if set(ES_DICT_REQUIRED) - dict_words: c4.append(f"ES 사용자 사전 누락 {sorted(set(ES_DICT_REQUIRED) - dict_words)}")
    if "kb" not in es.get("aliases", {}): c4.append("ES 별칭 kb")
    qd = parsed["qdrant-kb.json"]
    if set(qd) - {"collection_name", "collection", "payload_indexes", "alias", "point_payload_example"}: c4.append("Qdrant 정의 밖 최상위 키")
    if qd["collection"]["vectors"] != {"size": 1024, "distance": "Cosine"}: c4.append("Qdrant 1024·Cosine")
    if qd["alias"]["actions"][0]["create_alias"] != {"collection_name": "kb_v1", "alias_name": "kb"}: c4.append("Qdrant 별칭")
    valid_schema = {"keyword", "integer", "float", "bool", "geo", "datetime", "text", "uuid"}
    c4 += [f"Qdrant index {i['field_name']}" for i in qd["payload_indexes"] if i["field_schema"] not in valid_schema]
    c4 += [f"Qdrant payload {k}∉ES" for k in qd.get("point_payload_example", {}) if k not in props]
    C.append(("C4 검색 인덱스(ES·Qdrant)", "위반 0", not c4, "; ".join(c4) or f"ES PUT 본문·타입 10·nori 사전 {len(dict_words)}어·Qdrant OK"))

    # C5 그래프
    c5 = []
    schema_code = cypher_code((plat / "neo4j-schema.cypher").read_text(encoding="utf-8"))
    for lab in LABELS:
        if not re.search(rf"CREATE CONSTRAINT \w+ IF NOT EXISTS\s+FOR \(n:{lab}\) REQUIRE n\.id IS UNIQUE;", schema_code):
            c5.append(f"제약 {lab}")
    qpath = plat / "neo4j-queries.cypher"
    stmts = cypher_statements(qpath.read_text(encoding="utf-8")) if qpath.exists() else {}
    stmts = {k: v for k, v in stmts.items() if v.rstrip(";").strip()}
    merge_code = "\n".join(v for k, v in stmts.items() if k.startswith("ingest_"))
    c5 += [f"관계 {t} MERGE 문 없음" for t in REL_TYPES if not re.search(rf"MERGE\s*\([^)]*\)\s*-\[:{t}\]->", merge_code)]
    want_tpl = set(specs["retrieval.yaml"]["GraphResponse"]["properties"]["template"]["enum"]) - {"none"}
    c5 += [f"템플릿 {t} 없음" for t in sorted(want_tpl - set(stmts))]
    pp = stmts.get("product_promotions", "")
    for must in ("UNION", "Asia/Seoul", "status", "ended"):
        if must not in pp: c5.append(f"product_promotions에 {must} 없음")
    C.append(("C5 그래프(제약·관계 MERGE·템플릿)", "위반 0", not c5, "; ".join(c5) or f"제약 5·관계 5종 MERGE·템플릿 {sorted(want_tpl)}"))

    # retrieval DocType = 시드 doc_type (C4에 포함하지 않고 별도 표기)
    retr = specs["retrieval.yaml"]["DocType"]["enum"]
    if set(retr) != {"policy", "faq", "brand_guide", "product"}:
        C.append(("C6 retrieval DocType = 시드 doc_type", "일치", False, f"{retr}"))

    if "--inserts" in argv:
        Path(argv[argv.index("--inserts") + 1]).write_text(inserts(seed), encoding="utf-8", newline="\n")
    return report(C, today)


def report(C, today) -> int:
    ok = all(c[2] for c in C)
    print(f"# check_data — W1-P3-02 (기준일 {today})\n\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for n, c, p, v in C:
        print(f"| {n} | {c} | {'PASS' if p else 'FAIL'} | {v[:260]} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
