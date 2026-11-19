"""시드(app/data/seed) — 기대값 대조용. 시나리오 문서의 고정 값과 함께 쓴다."""
from __future__ import annotations

import json
from functools import lru_cache

from .paths import SEED_DIR


def _load(name: str):
    return json.loads((SEED_DIR / f"{name}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def products() -> dict[str, dict]:
    return {p["id"]: p for p in _load("products")}


@lru_cache(maxsize=None)
def promotions() -> dict[str, dict]:
    return {p["id"]: p for p in _load("promotions")}


@lru_cache(maxsize=None)
def categories() -> dict[str, dict]:
    return {c["id"]: c for c in _load("categories")}


@lru_cache(maxsize=None)
def all_ids() -> frozenset[str]:
    """citation id 가 될 수 있는 시드 ID 전체(상품·프로모션·정책·FAQ·브랜드 가이드·카테고리·브랜드·매장)."""
    ids = set(products()) | set(promotions()) | set(categories())
    for name in ("brands", "stores", "policy_docs", "faqs"):
        ids |= {x["id"] for x in _load(name)}
    ids.add(_load("brand_guide")["id"])
    return frozenset(ids)


def base_id(cid: str) -> str:
    """'POL-OMNI#제1조' 같은 청크 ID → 문서 ID."""
    return cid.split("#", 1)[0]


def promotions_applying_to(product_id: str) -> set[str]:
    p = products()[product_id]
    return {pid for pid, pr in promotions().items()
            if product_id in pr.get("product_ids", []) or p["category_id"] in pr.get("category_ids", [])}
