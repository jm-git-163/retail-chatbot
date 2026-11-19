"""W1-P3-02 그래프 실측 — 임시 Neo4j 컨테이너에 스키마를 적용하고 시드를 MERGE 한 뒤 조회 템플릿을 실행해 기대값과 대조한다.

1) neo4j-schema.cypher 문장 전부 실행(제약 5·인덱스 3), 두 번 실행해도 오류 없음(IF NOT EXISTS)
2) neo4j-queries.cypher 의 ingest_* 문장으로 시드 전체 MERGE, 두 번 실행해 노드·관계 수가 같음(멱등)
3) 조회 템플릿 4종 실행: 행 수·status·중복 0·예외/경고 없음
   - product_promotions: P-1023 @ 기준일 → 11D active + 07 ended, KST 경계 3건, 직접+카테고리 이중 연결 시 프로모션당 1행
   - 대조: 이전 템플릿(OPTIONAL MATCH 두 번 + date($at))의 결과/오류
4) 컨테이너 삭제, 남은 개수 출력
HTTP API(POST /db/neo4j/tx/commit)로 실행한다. 비밀번호는 실행 시 무작위(출력하지 않음, R-3).

사용: python app/tools/test_graph.py   (Docker 필요)
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_data import cypher_code, cypher_statements  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PLAT = ROOT / "app" / "platform" / "data"
SEED = ROOT / "app" / "data" / "seed"
IMG, NAME, URL = "neo4j:5.26-community", "w1p302-neo4jtest", "http://localhost:17474"
PW = secrets.token_urlsafe(18)
FAILS: list[str] = []

OLD_TEMPLATE = """MATCH (p:Product {id: $pid})
OPTIONAL MATCH path1 = (pr1:Promotion)-[:APPLIES_TO]->(p)
OPTIONAL MATCH path2 = (pr2:Promotion)-[:APPLIES_TO]->(:Category)<-[:IN_CATEGORY]-(p)
WITH [x IN collect(path1) + collect(path2) WHERE x IS NOT NULL] AS paths
UNWIND paths AS path
WITH path, head(nodes(path)) AS pr
WHERE pr.starts_on <= date($at) <= pr.ends_on
RETURN pr.id, [n IN nodes(path) | coalesce(n.id, n.name)] AS path"""


def sh(*args, check=True) -> str:
    r = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"{args[0]} {args[1]} → {r.returncode}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def cy(stmt: str, params: dict | None = None) -> tuple[list[dict], list, list]:
    body = json.dumps({"statements": [{"statement": stmt, "parameters": params or {}}]}, ensure_ascii=False).encode("utf-8")
    auth = base64.b64encode(f"neo4j:{PW}".encode()).decode()
    req = urllib.request.Request(f"{URL}/db/neo4j/tx/commit", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read())
    rows = []
    if res.get("results"):
        cols = res["results"][0]["columns"]
        rows = [dict(zip(cols, d["row"])) for d in res["results"][0]["data"]]
    return rows, res.get("errors", []), res.get("notifications", [])


def check(label: str, ok: bool, detail: str) -> None:
    print(f"| {label} | {'OK' if ok else 'FAIL'} | {detail} |")
    if not ok:
        FAILS.append(label)


def counts() -> dict:
    out = {}
    for lab in ("Product", "Category", "Brand", "Promotion", "Store"):
        out[lab] = cy(f"MATCH (n:{lab}) RETURN count(n) AS c")[0][0]["c"]
    for rel in ("IN_CATEGORY", "OF_BRAND", "APPLIES_TO", "PAIRS_WITH", "STOCKS"):
        out[rel] = cy(f"MATCH ()-[r:{rel}]->() RETURN count(r) AS c")[0][0]["c"]
    return out


def seed_rows() -> dict[str, list[dict]]:
    j = lambda n: json.loads((SEED / n).read_text(encoding="utf-8"))  # noqa: E731
    prods, promos = j("products.json"), j("promotions.json")
    return {
        "ingest_categories": j("categories.json"),
        "ingest_brands": j("brands.json"),
        "ingest_products": prods,
        "ingest_pairs": [{"product_id": p["id"], "paired_product_id": q} for p in prods for q in p["pairs_with"]],
        "ingest_promotions": promos,
        "ingest_promotion_targets": [{"promotion_id": pr["id"], "product_id": t, "category_id": None} for pr in promos for t in pr["product_ids"]]
        + [{"promotion_id": pr["id"], "product_id": None, "category_id": t} for pr in promos for t in pr["category_ids"]],
        "ingest_stores": j("stores.json"),
    }


def run() -> None:
    sh("docker", "run", "-d", "--name", NAME, "-p", "17474:7474", "-e", f"NEO4J_AUTH=neo4j/{PW}", IMG)
    print(f"$ docker run -d --name {NAME} -e NEO4J_AUTH=neo4j/<무작위> {IMG}")
    for _ in range(120):
        try:
            cy("RETURN 1")
            break
        except Exception:  # noqa: BLE001
            time.sleep(1)
    else:
        raise RuntimeError("Neo4j 준비 시간 초과")
    ver = cy("CALL dbms.components() YIELD name, versions, edition RETURN name, versions[0] AS v, edition")[0][0]
    print(f"Neo4j {ver['v']} {ver['edition']} 준비\n\n| 확인 | 결과 | 값 |\n|---|---|---|")

    ddl = [s.strip() for s in cypher_code((PLAT / "neo4j-schema.cypher").read_text(encoding="utf-8")).split(";") if s.strip()]
    for rnd in (1, 2):
        errs = [e for s in ddl for e in cy(s)[1]]
        check(f"스키마 적용 {rnd}회차({len(ddl)}문장)", not errs, f"오류 {len(errs)} {errs[:1]}")
    cons = cy("SHOW CONSTRAINTS YIELD name RETURN collect(name) AS n")[0][0]["n"]
    check("고유 제약 5", len(cons) == 5, str(sorted(cons)))

    stmts = cypher_statements((PLAT / "neo4j-queries.cypher").read_text(encoding="utf-8"))
    rows = seed_rows()
    want = {"Product": 30, "Category": 6, "Brand": 5, "Promotion": 6, "Store": 3,
            "IN_CATEGORY": 30, "OF_BRAND": 30, "APPLIES_TO": 10, "PAIRS_WITH": 8, "STOCKS": 26}
    for rnd in (1, 2):
        errs = []
        for name, data in rows.items():
            _, e, _ = cy(stmts[name], {"rows": data})
            errs += e
        got = counts()
        check(f"시드 MERGE {rnd}회차(ingest_* 7문장)", not errs and got == want, f"오류 {len(errs)} {errs[:1]} / {got}")

    def tpl(name, params):
        r, e, n = cy(stmts[name], params)
        return r, e, n

    print("\n### product_promotions (S2)\n\n| 입력 | 결과 | 행(object·status·경로 수) |\n|---|---|---|")
    cases = [("P-1023", "2026-11-14T12:00:00+09:00", {"PR-2026-11D": "active", "PR-2026-07": "ended"}),
             ("P-1023", "2026-11-30T23:59:59+09:00", {"PR-2026-11D": "active", "PR-2026-07": "ended"}),
             ("P-1023", "2026-12-01T00:00:00+09:00", {"PR-2026-11D": "ended", "PR-2026-07": "ended"}),
             ("P-1023", "2026-11-30T15:30:00Z", {"PR-2026-11D": "ended", "PR-2026-07": "ended"}),
             ("P-1012", "2026-11-14T12:00:00+09:00", {"PR-2026-11A": "active"}),
             ("P-1027", "2026-11-14T12:00:00+09:00", {"PR-2026-11B": "active"})]
    for pid, at, exp in cases:
        r, e, n = tpl("product_promotions", {"pid": pid, "at": at})
        got = {x["object"]: x["status"] for x in r}
        objs = [x["object"] for x in r]
        ok = not e and not n and got == exp and len(objs) == len(set(objs))
        print(f"| {pid} @ {at} | {'OK' if ok else 'FAIL'} | {[(x['object'], x['status'], len(x['paths'])) for x in r]} 오류 {len(e)} 경고 {len(n)} |")
        if not ok:
            FAILS.append(f"product_promotions {pid} {at}")
    r, _, _ = tpl("product_promotions", {"pid": "P-1023", "at": "2026-11-14T12:00:00+09:00"})
    print(f"\n경로 예(P-1023): {json.dumps([x['paths'] for x in r], ensure_ascii=False)}\n")

    # 이중 연결(직접 + 카테고리 경유) — 프로모션당 1행이어야 함
    cy("MATCH (pr:Promotion {id: 'PR-2026-07'}), (p:Product {id: 'P-1023'}) MERGE (pr)-[:APPLIES_TO]->(p)")
    r, e, n = tpl("product_promotions", {"pid": "P-1023", "at": "2026-11-14T12:00:00+09:00"})
    objs = [x["object"] for x in r]
    p07 = next((x for x in r if x["object"] == "PR-2026-07"), {})
    check("이중 연결 시 중복 0(PR-2026-07 직접+카테고리 임시 추가)", objs.count("PR-2026-07") == 1 and len(p07.get("paths", [])) == 2,
          f"행 {objs}, PR-2026-07 경로 {len(p07.get('paths', []))}개")
    old_rows, old_err, _ = cy(OLD_TEMPLATE, {"pid": "P-1023", "at": "2026-11-14"})
    print(f"| 대조: 이전 템플릿(at='2026-11-14', 같은 이중 연결) | 참고 | {len(old_rows)}행 {[x['pr.id'] for x in old_rows]} — 종료 07 은 걸러져 AC-FR05-2 안내 불가 |")
    nofilter = OLD_TEMPLATE.replace("WHERE pr.starts_on <= date($at) <= pr.ends_on\n", "")
    nf_rows, _, _ = cy(nofilter, {"pid": "P-1023"})
    ids = [x["pr.id"] for x in nf_rows]
    print(f"| 대조: 이전 템플릿 날짜 조건 제거(같은 이중 연결) | 참고 | {len(nf_rows)}행 {ids} — OPTIONAL MATCH 곱으로 같은 경로 중복 {len(ids) - len({json.dumps(x['path']) for x in nf_rows})}건 |")
    _, old_err2, _ = cy(OLD_TEMPLATE, {"pid": "P-1023", "at": "2026-11-14T12:00:00+09:00"})
    print(f"| 대조: 이전 템플릿(at=date-time 문자열) | 참고 | 오류 {[x.get('code') for x in old_err2]} {(old_err2[0]['message'][:90] if old_err2 else '')} |")
    cy("MATCH (:Promotion {id: 'PR-2026-07'})-[r:APPLIES_TO]->(:Product {id: 'P-1023'}) DELETE r")
    check("임시 관계 삭제 후 APPLIES_TO 10", counts()["APPLIES_TO"] == 10, str(counts()["APPLIES_TO"]))

    print("\n### 나머지 템플릿\n\n| 템플릿·입력 | 결과 | 행 |\n|---|---|---|")
    others = [
        ("category_promotions", {"cid": "C-BEDDING", "at": "2026-11-14T12:00:00+09:00"}, lambda r: {x["object"]: x["status"] for x in r} == {"PR-2026-11B": "active"}),
        ("category_promotions", {"cid": "C-RUG", "at": "2026-11-14T12:00:00+09:00"}, lambda r: {x["object"]: x["status"] for x in r} == {"PR-2026-11C": "active"}),
        ("category_promotions", {"cid": "C-SHIRT", "at": "2026-11-14T12:00:00+09:00"}, lambda r: {x["object"]: x["status"] for x in r} == {"PR-2026-07": "ended", "PR-2026-11D": "active"}),
        ("product_co_purchase", {"pid": "P-1023"}, lambda r: [x["object"] for x in r] == ["P-1006", "P-1007"]),
        ("product_co_purchase", {"pid": "P-1006"}, lambda r: [x["object"] for x in r] == ["P-1005", "P-1023"]),
        ("brand_stores", {"bid": "B-LINO"}, lambda r: [x["object"] for x in r] == ["S-GANGNAM", "S-HAEUNDAE"]),
    ]
    for name, params, ok_fn in others:
        r, e, n = tpl(name, params)
        ok = not e and not n and ok_fn(r)
        summary = [(x["object"], x.get("status") or x.get("name"), x.get("scopes") or x.get("product_ids") or x.get("price")) for x in r]
        print(f"| {name} {params} | {'OK' if ok else 'FAIL'} | {summary} 오류 {len(e)} 경고 {len(n)} |")
        if not ok:
            FAILS.append(f"{name} {params}")


def main() -> int:
    print(f"# W1-P3-02 그래프 실측 ({time.strftime('%Y-%m-%d %H:%M:%S')})\n")
    try:
        run()
    except Exception as e:  # noqa: BLE001
        FAILS.append(f"예외: {e}")
        print(f"\n예외: {e}")
    finally:
        sh("docker", "rm", "-f", NAME, check=False)
        left = sh("docker", "ps", "-a", "--filter", f"name={NAME}", "-q", check=False)
        print(f"\n$ docker rm -f {NAME} → 남은 컨테이너: {len(left.split()) if left else 0}")
    print(f"\n종합: {'PASS' if not FAILS else 'FAIL — ' + '; '.join(FAILS)}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
