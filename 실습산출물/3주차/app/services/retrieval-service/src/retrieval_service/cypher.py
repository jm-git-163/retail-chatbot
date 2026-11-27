"""Neo4j 문장 로더 — 템플릿을 새로 쓰지 않고 platform 파일을 **런타임에 그대로 읽는다**.

- `neo4j-queries.cypher`: "// @name <이름>" 줄 다음부터 ";" 까지가 한 문장(파일 머리 주석의 형식).
  파서 규칙은 app/tools/check_data.py 의 cypher_statements 와 같다.
- `neo4j-schema.cypher`: 주석을 빼고 ";" 로 나눈 DDL 문장들(IF NOT EXISTS 라 반복 실행 가능).
파일 위치 = 설정 PLATFORM_DATA_DIR(기본: 저장소의 app/platform/data, 이미지 안에서는 /app/platform-data).
"""
from __future__ import annotations

import re
from pathlib import Path

QUERY_TEMPLATES = ("product_promotions", "category_promotions", "product_co_purchase", "brand_stores")
INGEST_ORDER = ("ingest_categories", "ingest_brands", "ingest_products", "ingest_pairs",
                "ingest_promotions", "ingest_promotion_targets", "ingest_stores")


def strip_comments(text: str) -> str:
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


def parse_statements(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r"^// @name (\w+)\r?\n(.*?;)", text, re.S | re.M):
        out[m.group(1)] = strip_comments(m.group(2)).strip()
    return out


def parse_ddl(text: str) -> list[str]:
    return [s.strip() for s in strip_comments(text).split(";") if s.strip()]


def load_statements(platform_dir: Path) -> dict[str, str]:
    stmts = parse_statements((platform_dir / "neo4j-queries.cypher").read_text(encoding="utf-8"))
    missing = [n for n in (*QUERY_TEMPLATES, *INGEST_ORDER) if n not in stmts]
    if missing:
        raise ValueError(f"neo4j-queries.cypher missing statements: {missing}")
    return stmts


def load_ddl(platform_dir: Path) -> list[str]:
    return parse_ddl((platform_dir / "neo4j-schema.cypher").read_text(encoding="utf-8"))
