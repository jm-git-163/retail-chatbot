"""check_data.py 음성 시험 — 산출물 사본을 하나씩 변조해 검사기가 기대한 검사에서 FAIL 하는지 확인한다.

D1~D11: 최초 작성 변조, X1~X9: qc-chief 반려(F13) 변조, X10~X12: 재작업 보강(F12·F9·S1 고정)
사용: uv run --with pyyaml --with pglast app/tools/test_check_data.py
"""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_data as cd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SEED = "app/data/seed"
CAT_SQL = "app/services/catalog-service/src/main/resources/db/migration/V1__init.sql"
CHAT_SQL = "app/services/chat-service/src/main/resources/db/migration/V1__init.sql"
ES = "app/platform/data/es-index-kb.json"


def jedit(rel, fn):
    def f(root: Path):
        p = root / rel
        d = json.loads(p.read_text(encoding="utf-8"))
        fn(d)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return f


def sub(rel, old, new):
    def f(root: Path):
        p = root / rel
        t = p.read_text(encoding="utf-8")
        assert old in t, (rel, old)
        p.write_text(t.replace(old, new, 1), encoding="utf-8")
    return f


def resub(rel, pattern, new):
    def f(root: Path):
        p = root / rel
        t2, n = re.subn(pattern, new, p.read_text(encoding="utf-8"), count=1, flags=re.M)
        assert n == 1, (rel, pattern)
        p.write_text(t2, encoding="utf-8")
    return f


def comment_code(rel):
    """주석이 아닌 줄을 모두 주석으로 바꾼다(관계가 주석에만 남은 상태)."""
    def f(root: Path):
        p = root / rel
        lines = p.read_text(encoding="utf-8").splitlines()
        p.write_text("\n".join(x if not x.strip() or x.lstrip().startswith("//") else "// " + x for x in lines) + "\n", encoding="utf-8")
    return f


def item(rel, i, fn):
    return jedit(rel, lambda d: fn(next(x for x in d if x["id"] == i)))


CASES = [
    ("D1 상품 1개 삭제(29개)", [jedit(f"{SEED}/products.json", lambda d: d.pop())], "N1"),
    ("D2 상품 카테고리 참조 깨짐", [jedit(f"{SEED}/products.json", lambda d: d[0].update(category_id="C-NONE"))], "R1"),
    ("D3 FAQ 답변에 이메일 삽입", [jedit(f"{SEED}/faqs.json", lambda d: d[0].update(answer=d[0]["answer"] + " 문의: kim.test@example.com"))], "P1"),
    ("D4 종료 프로모션을 진행 중으로 변경", [jedit(f"{SEED}/promotions.json", lambda d: d[0].update(ends_on="2026-12-31"))], "S1"),
    ("D5 catalog SQL 문법 오류", [sub(CAT_SQL, "CREATE TABLE catalog.brand (", "CREATE TABL catalog.brand (")], "Q1"),
    ("D6 chat.feedback 테이블 삭제", [sub(CHAT_SQL, "CREATE TABLE chat.feedback (", "CREATE TABLE chat.feedback_x (")], "Q2"),
    ("D7 product.material 컬럼 삭제(API 불일치)", [resub(CAT_SQL, r"^    material    VARCHAR\(100\),.*\n", "")], "C1"),
    ("D8 Qdrant 차원 768", [jedit("app/platform/data/qdrant-kb.json", lambda d: d["collection"]["vectors"].update(size=768))], "C4"),
    ("D9 Neo4j Store 고유 제약 삭제", [sub("app/platform/data/neo4j-schema.cypher", "CREATE CONSTRAINT store_id_unique IF NOT EXISTS\nFOR (n:Store) REQUIRE n.id IS UNIQUE;", "")], "C5"),
    ("D10 ES body 분석기를 standard로", [jedit(ES, lambda d: d["mappings"]["properties"]["body"].update(analyzer="standard"))], "C4"),
    ("D11 JSON 파손", [sub(f"{SEED}/stores.json", "[", "[[")], "J1"),
    # qc-chief 변조 X1~X9
    ("X1 SQL intent CHECK에서 out_of_scope 삭제", [sub(CHAT_SQL, "'S4', 'out_of_scope')", "'S4')")], "C2"),
    ("X2 rating CHECK를 like/dislike로", [sub(CHAT_SQL, "rating IN ('up', 'down')", "rating IN ('like', 'dislike')")], "C2"),
    ("X3 FAQ-02 6,000→5,000", [item(f"{SEED}/faqs.json", "FAQ-02", lambda x: x.update(answer=x["answer"].replace("6,000원", "5,000원")))], "F1"),
    ("X4a FAQ에 주소 삽입", [item(f"{SEED}/faqs.json", "FAQ-14", lambda x: x.update(answer=x["answer"] + " 반품지: 서울시 강남구 테헤란로 123"))], "P1"),
    ("X4b FAQ에 주문번호 삽입", [item(f"{SEED}/faqs.json", "FAQ-14", lambda x: x.update(answer=x["answer"] + " 예: 주문번호 20261114-000123"))], "P1"),
    ("X5 Neo4j 관계를 주석에만 남김", [comment_code("app/platform/data/neo4j-queries.cypher")], "C5"),
    ("X6 product.price를 TEXT로", [sub(CAT_SQL, "price       INTEGER", "price       TEXT")], "C3"),
    ("X7 promotion.channel CHECK에서 all 삭제", [sub(CAT_SQL, "channel IN ('online', 'store', 'all')", "channel IN ('online', 'store')")], "C2"),
    ("X8 P-1023 가격 55,000", [item(f"{SEED}/products.json", "P-1023", lambda x: x.update(price=55000))], "S1"),
    ("X9 ES valid_from을 text로", [jedit(ES, lambda d: d["mappings"]["properties"]["valid_from"].update(type="text"))], "C4"),
    # 보강
    ("X10 ES 본문에 _comment 재삽입(PUT 400)", [jedit(ES, lambda d: d.update(_comment="설명"))], "C4"),
    ("X11 S1 대표 상품 이탈(P-1021 소재 면)", [item(f"{SEED}/products.json", "P-1021", lambda x: x.update(materials=["면"]))], "S1"),
    ("X12 기준일 2026-11-24(시드 유효 기간 밖)", [("--today", "2026-11-24")], "S1"),
]


def run(muts) -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel in ("app/data", "app/platform", "app/services", "P3_설계/api"):
            shutil.copytree(ROOT / rel, root / rel, ignore=shutil.ignore_patterns("build", "node_modules"))
        args = ["--root", str(root)]
        for m in muts:
            if isinstance(m, tuple):
                args += list(m)
            else:
                m(root)
        buf = io.StringIO()
        with redirect_stdout(buf):
            cd.main(args)
        return [line.split("|")[1].strip().split(" ")[0] for line in buf.getvalue().splitlines()
                if line.startswith("| ") and "| FAIL |" in line]


def main() -> int:
    ok = True
    print("| 사례 | 기대 FAIL 검사 | FAIL한 검사 | 판정 |\n|---|---|---|---|")
    base = run([])
    print(f"| 원본 | (없음) | {','.join(base) or '-'} | {'OK' if not base else 'NG'} |")
    ok &= not base
    hit = 0
    for name, muts, want in CASES:
        fails = run(muts)
        good = want in fails
        hit += good
        ok &= good
        print(f"| {name} | {want} | {','.join(fails) or '-'} | {'탐지' if good else '미탐지'} |")
    print(f"\n탐지 {hit}/{len(CASES)} · 종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
