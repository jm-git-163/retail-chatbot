"""check_data.py 음성 시험 — 산출물 사본을 하나씩 변조해 검사기가 FAIL 하는지 확인한다.

사용: uv run --with pyyaml --with pglast app/tools/test_check_data.py
"""
from __future__ import annotations

import io
import json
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


CASES = [
    ("D1 상품 1개 삭제(29개)", [jedit(f"{SEED}/products.json", lambda d: d.pop())], "N1"),
    ("D2 상품 카테고리 참조 깨짐", [jedit(f"{SEED}/products.json", lambda d: d[0].update(category_id="C-NONE"))], "R1"),
    ("D3 FAQ 답변에 이메일 삽입", [jedit(f"{SEED}/faqs.json", lambda d: d[0].update(answer=d[0]["answer"] + " 문의: kim.test@example.com"))], "P1"),
    ("D4 종료 프로모션을 진행 중으로 변경", [jedit(f"{SEED}/promotions.json", lambda d: d[0].update(ends_on="2026-12-31"))], "S1"),
    ("D5 catalog SQL 문법 오류", [sub(CAT_SQL, "CREATE TABLE catalog.brand (", "CREATE TABL catalog.brand (")], "Q1"),
    ("D6 chat.feedback 테이블 삭제", [sub(CHAT_SQL, "CREATE TABLE chat.feedback (", "CREATE TABLE chat.feedback_x (")], "Q2"),
    ("D7 product.material 컬럼 삭제(API 불일치)", [sub(CAT_SQL, "    material    VARCHAR(100),\n", "")], "C1"),
    ("D8 Qdrant 차원 768", [jedit("app/platform/data/qdrant-kb.json", lambda d: d["collection"]["vectors"].update(size=768))], "C1"),
    ("D9 Neo4j Store 고유 제약 삭제", [sub("app/platform/data/neo4j-schema.cypher", "CREATE CONSTRAINT store_id_unique IF NOT EXISTS\nFOR (n:Store) REQUIRE n.id IS UNIQUE;", "")], "C1"),
    ("D10 ES body 분석기를 standard로", [jedit("app/platform/data/es-index-kb.json", lambda d: d["mappings"]["properties"]["body"].update(analyzer="standard"))], "C1"),
    ("D11 JSON 파손", [sub(f"{SEED}/stores.json", "[", "[[")], "J1"),
]


def run(muts) -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel in ("app/data", "app/platform", "app/services", "P3_설계/api"):
            shutil.copytree(ROOT / rel, root / rel, ignore=shutil.ignore_patterns("build", "node_modules"))
        for m in muts:
            m(root)
        buf = io.StringIO()
        with redirect_stdout(buf):
            cd.main(["--root", str(root)])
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
