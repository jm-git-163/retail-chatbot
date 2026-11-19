"""테스트 공통 — 외부 서비스 없이 도는 가짜 저장소·임베딩과 계약(retrieval.yaml) 검증기."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import math
import re
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from retrieval_service.config import Settings
from retrieval_service.cypher import load_ddl, load_statements
from retrieval_service.entities import EntityDictionary
from retrieval_service.service import Deps

SERVICE_DIR = Path(__file__).resolve().parents[1]
WEEK_DIR = Path(__file__).resolve().parents[4]  # 실습산출물/1주차
CONTRACT = WEEK_DIR / "P3_설계" / "api" / "retrieval.yaml"
PLATFORM = WEEK_DIR / "app" / "platform" / "data"
SEED = WEEK_DIR / "app" / "data" / "seed"
DIM = 1024


# ── 계약 스키마 ──────────────────────────────────────────────────────────────────

def _to_jsonschema(node, strict: bool):
    """OpenAPI 3.0 스키마 → JSON Schema 2020-12. nullable → type 배열, $ref → $defs.
    strict=True 면 properties 가 있고 additionalProperties 가 정해지지 않은 객체에 additionalProperties:false 를 넣어
    필드 이름 오타(계약에 없는 키)까지 잡는다."""
    if isinstance(node, list):
        return [_to_jsonschema(x, strict) for x in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for k, v in node.items():
        if k in ("example", "examples", "description", "summary"):
            continue
        if k == "$ref":
            out[k] = v.replace("#/components/schemas/", "#/$defs/")
        elif k == "properties":
            out[k] = {pk: _to_jsonschema(pv, strict) for pk, pv in v.items()}
        else:
            out[k] = _to_jsonschema(v, strict)
    if out.pop("nullable", False) and "type" in out:
        out["type"] = [out["type"], "null"]
    if strict and "properties" in out and "additionalProperties" not in out:
        out["additionalProperties"] = False
    return out


@pytest.fixture(scope="session")
def contract():
    spec = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    defs = _to_jsonschema(spec["components"]["schemas"], strict=True)

    def validate(name: str, instance) -> None:
        Draft202012Validator({"$defs": defs, "$ref": f"#/$defs/{name}"}).validate(instance)

    validate.spec = spec
    return validate


# ── 가짜 임베딩: 문자 2-gram 해시 → 1024차원 단위 벡터(결정적) ───────────────────────

def hash_embed(text: str, dim: int = DIM) -> list[float]:
    v = [0.0] * dim
    t = re.sub(r"\s+", "", text)
    grams = [t[i:i + 2] for i in range(max(1, len(t) - 1))] or [t]
    for g in grams:
        h = int.from_bytes(hashlib.sha256(g.encode("utf-8")).digest()[:8], "big")
        v[h % dim] += 1.0 if (h >> 63) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class FakeEmbedder:
    def __init__(self):
        self.fail: Exception | None = None
        self.delay = 0.0
        self.calls: list[dict] = []

    async def embed(self, texts, timeout):
        from retrieval_service.logging_setup import current_request_id

        self.calls.append({"n": len(texts), "timeout": timeout, "request_id": current_request_id()})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        return [hash_embed(t) for t in texts]


# ── 필터 의미(ES·Qdrant 공통 기준): doc_type 정확 일치, tags 하나라도 일치 ───────────────

def match_filters(doc: dict, filters: dict | None) -> bool:
    f = filters or {}
    if f.get("doc_type") and doc.get("doc_type") != f["doc_type"]:
        return False
    if f.get("tags") and not set(doc.get("tags") or []) & set(f["tags"]):
        return False
    return True


class FakeKeyword:
    """ES 대역: _id(chunk_id) 키 저장, 질의 어절이 title·body 에 들어 있는 수로 순위."""

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.index_exists = False
        self.created = 0
        self.fail: Exception | None = None
        self.calls: list[dict] = []

    async def search(self, query, size, filters):
        from retrieval_service.logging_setup import current_request_id

        self.calls.append({"query": query, "size": size, "filters": copy.deepcopy(filters), "request_id": current_request_id()})
        if self.fail:
            raise self.fail
        terms = [t for t in query.split() if t]
        scored = []
        for d in self.docs.values():
            if not match_filters(d, filters):
                continue
            text = d["title"] + " " + d["body"]
            s = sum(text.count(t) for t in terms)
            if s:
                scored.append((-s, d["chunk_id"], d))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [copy.deepcopy(d) for _, _, d in scored[:size]]

    async def ensure_index(self):
        if self.index_exists:
            return False
        self.index_exists, self.created = True, self.created + 1
        return True

    async def index_docs(self, docs):
        for d in docs:
            self.docs[d["chunk_id"]] = copy.deepcopy(d)
        return len(docs)

    async def ping(self):
        if self.fail:
            raise self.fail


class FakeVector:
    """Qdrant 대역: point id 키 저장, 코사인 유사도 순위."""

    def __init__(self):
        self.points: dict[str, tuple[list[float], dict]] = {}
        self.collection_exists = False
        self.created = 0
        self.fail: Exception | None = None
        self.calls: list[dict] = []

    async def search(self, vector, limit, filters):
        self.calls.append({"limit": limit, "filters": copy.deepcopy(filters)})
        if self.fail:
            raise self.fail
        scored = []
        for pid, (v, payload) in self.points.items():
            if match_filters(payload, filters):
                scored.append((-sum(a * b for a, b in zip(vector, v)), payload["chunk_id"], payload))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [copy.deepcopy(p) for _, _, p in scored[:limit]]

    async def ensure_collection(self):
        if self.collection_exists:
            return False
        self.collection_exists, self.created = True, self.created + 1
        return True

    async def upsert(self, points):
        for pid, vec, payload in points:
            assert len(vec) == DIM
            self.points[pid] = (vec, copy.deepcopy(payload))
        return len(points)

    async def ping(self):
        if self.fail:
            raise self.fail


class FakeGraph:
    """Neo4j 대역. ingest_* 문장은 MERGE 의미(집합)로 흉내, count 문장은 집합 크기, 템플릿은 canned 행."""

    def __init__(self, statements: dict[str, str]):
        self.by_text = {v: k for k, v in statements.items()}
        self.nodes: set[tuple[str, str]] = set()
        self.rels: set[tuple[str, str, str]] = set()
        self.canned: dict[tuple[str, str], list[dict]] = {}
        self.fail: Exception | None = None
        self.calls: list[tuple[str, dict]] = []

    async def run(self, statement, params=None, timeout=None):
        params = params or {}
        name = self.by_text.get(statement)
        self.calls.append((name or statement, params))
        if self.fail:
            raise self.fail
        m = re.fullmatch(r"MATCH \(n:(\w+)\) RETURN count\(n\) AS c", statement)
        if m:
            return [{"c": sum(1 for lab, _ in self.nodes if lab == m.group(1))}]
        m = re.fullmatch(r"MATCH \(\)-\[r:(\w+)\]->\(\) RETURN count\(r\) AS c", statement)
        if m:
            return [{"c": sum(1 for t, _, _ in self.rels if t == m.group(1))}]
        rows = params.get("rows", [])
        N, R = self.nodes.add, self.rels.add
        if name == "ingest_categories":
            [N(("Category", r["id"])) for r in rows]
        elif name == "ingest_brands":
            [N(("Brand", r["id"])) for r in rows]
        elif name == "ingest_products":
            for r in rows:
                N(("Product", r["id"]))
                R(("IN_CATEGORY", r["id"], r["category_id"]))
                R(("OF_BRAND", r["id"], r["brand_id"]))
        elif name == "ingest_pairs":
            [R(("PAIRS_WITH", r["product_id"], r["paired_product_id"])) for r in rows]
        elif name == "ingest_promotions":
            [N(("Promotion", r["id"])) for r in rows]
        elif name == "ingest_promotion_targets":
            [R(("APPLIES_TO", r["promotion_id"], r["product_id"] or r["category_id"])) for r in rows]
        elif name == "ingest_stores":
            for r in rows:
                N(("Store", r["id"]))
                [R(("STOCKS", r["id"], p)) for p in r["product_ids"]]
        elif name in ("product_promotions", "category_promotions", "product_co_purchase", "brand_stores"):
            key = params.get("pid") or params.get("cid") or params.get("bid")
            return copy.deepcopy(self.canned.get((name, key), []))
        return []

    async def ping(self):
        if self.fail:
            raise self.fail


@pytest.fixture
def settings() -> Settings:
    return replace(Settings(), seed_dir=SEED, platform_data_dir=PLATFORM, fixed_now="2026-11-14T12:00:00+09:00",
                   search_timeout_s=1.0, embed_timeout_s=0.8)


@pytest.fixture
def deps(settings) -> Deps:
    stmts = load_statements(PLATFORM)
    return Deps(settings=settings, keyword=FakeKeyword(), vector=FakeVector(), graph=FakeGraph(stmts),
                embedder=FakeEmbedder(), entities=EntityDictionary.from_seed(SEED), statements=stmts,
                ddl=load_ddl(PLATFORM))


@pytest.fixture
def client(deps):
    from fastapi.testclient import TestClient

    from retrieval_service.app import create_app

    app = create_app(deps=deps)
    with TestClient(app) as c:
        c.deps = deps
        c.app_ref = app
        yield c
