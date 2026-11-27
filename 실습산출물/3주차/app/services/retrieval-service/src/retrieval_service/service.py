"""검색·그래프·색인 로직. 저장소는 stores.py 인터페이스로 주입받는다."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .chunking import chunks_from_seed, load_graph_seed, load_kb_seed, point_id
from .config import Settings
from .cypher import INGEST_ORDER
from .entities import EntityDictionary, select_template
from .logging_setup import log
from .rrf import rrf_fuse
from .stores import Embedder, GraphStore, KeywordStore, VectorStore

logger = logging.getLogger("retrieval_service")
KST = timezone(timedelta(hours=9))
PROMO_TEMPLATES = ("product_promotions", "category_promotions")
GRAPH_LABELS = ("Product", "Category", "Brand", "Promotion", "Store")
GRAPH_RELS = ("IN_CATEGORY", "OF_BRAND", "APPLIES_TO", "PAIRS_WITH", "STOCKS")


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Deps:
    settings: Settings
    keyword: KeywordStore
    vector: VectorStore
    graph: GraphStore
    embedder: Embedder
    entities: EntityDictionary
    statements: dict[str, str]
    ddl: list[str]


# ── Hybrid ──────────────────────────────────────────────────────────────────────

def make_source(doc: dict) -> str:
    """Hit.source = title + clause_no(app/platform/data/README.md 필드 대응표). 조항이 없으면 title."""
    title = doc.get("title") or doc.get("source") or ""
    return f"{title} {doc['clause_no']}".strip() if doc.get("clause_no") else title


def make_snippet(body: str, limit: int) -> str:
    body = " ".join((body or "").split())
    return body if len(body) <= limit else body[: max(1, limit - 1)].rstrip() + "…"


async def _vector_branch(deps: Deps, query: str, n: int, filters: dict | None) -> list[dict]:
    vec = (await deps.embedder.embed([query], timeout=deps.settings.embed_timeout_s))[0]
    return await deps.vector.search(vec, n, filters)


async def native_hybrid_search(deps: Deps, query: str, top_k: int, n: int, filters: dict | None) -> dict:
    """AI Search 하이브리드 1회(서버 RRF, W3-P3-01 §4.3). 임베딩 실패 = 키워드만(degraded), 의미는 split 과 같다.
    응답에 검색기별 순위가 없으므로 bm25_rank·vector_rank 는 null(계약상 nullable), score = @search.score 대신 순위 역수."""
    s = deps.settings
    # 시간 예산(1주차 아키텍처 §4.2): 임베딩 + 검색 합계가 search_timeout_s 안 — 순서대로 기다리므로 남은 시간만 준다(R1)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + s.search_timeout_s
    degraded = False
    try:
        budget = min(s.embed_timeout_s, deadline - loop.time())
        vec = (await asyncio.wait_for(deps.embedder.embed([query], timeout=budget), timeout=budget))[0]
    except Exception as e:  # noqa: BLE001
        degraded, vec = True, None
        log(logger, logging.WARNING, "embedding failed; keyword only (degraded)", reason=type(e).__name__)
    try:
        left = max(0.05, deadline - loop.time())
        if vec is None:
            docs = await asyncio.wait_for(deps.keyword.search(query, n, filters), timeout=left)
        else:
            docs = await asyncio.wait_for(deps.vector.hybrid(query, vec, n, n, filters), timeout=left)
    except Exception as e:  # noqa: BLE001
        log(logger, logging.ERROR, "hybrid search failed", reason=type(e).__name__)
        raise ServiceError(503, "ES_UNAVAILABLE", f"search unavailable ({type(e).__name__})") from e
    hits = []
    for rank, d in enumerate(docs[:top_k], start=1):
        hits.append({
            "doc_id": d["doc_id"], "chunk_id": d["chunk_id"], "title": d.get("title", ""),
            "snippet": make_snippet(d.get("body", ""), s.snippet_chars), "score": 1.0 / (s.rrf_k + rank),
            "bm25_rank": rank if vec is None else None, "vector_rank": None,
            "source": make_source(d), "doc_type": d["doc_type"],
        })
    log(logger, logging.INFO, "hybrid search (native)", hits=len(hits), degraded=degraded, candidates=n, top_k=top_k)
    return {"hits": hits, "degraded": degraded}


async def hybrid_search(deps: Deps, query: str, top_k: int, candidates: int | None, filters: dict | None) -> dict:
    s = deps.settings
    n = candidates or s.hybrid_candidates
    if s.hybrid_mode == "native" and hasattr(deps.vector, "hybrid"):
        return await native_hybrid_search(deps, query, top_k, n, filters)
    bm25_t = asyncio.wait_for(deps.keyword.search(query, n, filters), timeout=s.search_timeout_s)
    vec_t = asyncio.wait_for(_vector_branch(deps, query, n, filters), timeout=s.search_timeout_s)
    bm25_res, vec_res = await asyncio.gather(bm25_t, vec_t, return_exceptions=True)

    degraded = False
    if isinstance(vec_res, BaseException):
        degraded = True
        log(logger, logging.WARNING, "vector search failed; BM25 only (degraded)", reason=type(vec_res).__name__)
        vec_res = []
    if isinstance(bm25_res, BaseException):
        # 계약은 embed 실패(벡터 쪽)만 정의(degraded). BM25 실패는 부분 결과로 내지 않고 503 — 결정 사항(보고서)
        log(logger, logging.ERROR, "bm25 search failed", reason=type(bm25_res).__name__, vector_failed=degraded)
        raise ServiceError(503, "ES_UNAVAILABLE", f"elasticsearch unavailable ({type(bm25_res).__name__})")

    docs: dict[str, dict] = {}
    for d in [*vec_res, *bm25_res]:  # 같은 chunk_id 면 ES _source 를 우선(나중에 덮어씀)
        docs[d["chunk_id"]] = d
    fused = rrf_fuse({"bm25": [d["chunk_id"] for d in bm25_res], "vector": [d["chunk_id"] for d in vec_res]}, k=s.rrf_k)
    hits = []
    for f in fused[:top_k]:
        d = docs[f.key]
        hits.append({
            "doc_id": d["doc_id"], "chunk_id": d["chunk_id"], "title": d.get("title", ""),
            "snippet": make_snippet(d.get("body", ""), s.snippet_chars), "score": f.score,
            "bm25_rank": f.ranks["bm25"], "vector_rank": f.ranks["vector"],
            "source": make_source(d), "doc_type": d["doc_type"],
        })
    log(logger, logging.INFO, "hybrid search", bm25=len(bm25_res), vector=len(vec_res), hits=len(hits),
        degraded=degraded, candidates=n, top_k=top_k)
    return {"hits": hits, "degraded": degraded}


# ── Graph ───────────────────────────────────────────────────────────────────────

def resolve_at(at: datetime | None, settings: Settings) -> str:
    if at is None:
        at = datetime.fromisoformat(settings.fixed_now) if settings.fixed_now else datetime.now(KST)
    if at.tzinfo is None:
        raise ServiceError(400, "BAD_REQUEST", "at must include a UTC offset (RFC 3339 date-time)")
    return at.isoformat()


def row_to_fact(template: str, row: dict) -> dict:
    row = dict(row)
    subject, relation, obj = row.pop("subject"), row.pop("relation"), row.pop("object")
    if template in PROMO_TEMPLATES:
        paths = row.get("paths") or []
        path = paths[0] if paths else []
        props = row  # status·starts_on·ends_on·channel·stackable·paths(+scopes)
    else:
        path = row.pop("path", [])
        props = row  # co_purchase: name·price, brand_stores: name·product_ids
    return {"subject": subject, "relation": relation, "object": obj, "path": path, "properties": props}


async def graph_search(deps: Deps, query: str, at: datetime | None) -> dict:
    s = deps.settings
    at_s = resolve_at(at, s)
    entities = deps.entities.find(query)
    template, targets = select_template(query, entities, max_targets=s.graph_max_entities)
    facts: list[dict] = []
    if template != "none":
        param = {"product_promotions": "pid", "product_co_purchase": "pid",
                 "category_promotions": "cid", "brand_stores": "bid"}[template]
        stmt = deps.statements[template]
        try:
            for ent in targets:
                params = {param: ent.id}
                if template in PROMO_TEMPLATES:
                    params["at"] = at_s
                rows = await asyncio.wait_for(deps.graph.run(stmt, params, timeout=s.graph_timeout_s),
                                              timeout=s.graph_timeout_s + 0.5)
                facts += [row_to_fact(template, r) for r in rows]
        except ServiceError:
            raise
        except Exception as e:  # noqa: BLE001
            log(logger, logging.ERROR, "graph query failed", template=template, reason=type(e).__name__)
            raise ServiceError(503, "NEO4J_UNAVAILABLE", f"neo4j unavailable ({type(e).__name__})") from e
    log(logger, logging.INFO, "graph search", template=template, entities=[e.id for e in entities], facts=len(facts))
    return {"entities": [e.as_dict() for e in entities], "template": template, "facts": facts}


# ── Ingest ──────────────────────────────────────────────────────────────────────

async def ingest_seed(deps: Deps) -> dict:
    s = deps.settings
    seed = load_kb_seed(s.seed_dir)
    chunks = chunks_from_seed(seed, max_chars=s.chunk_max_chars)
    documents = len({(c.doc_type, c.doc_id) for c in chunks})

    vectors: list[list[float]] = []
    texts = [c.embed_text() for c in chunks]
    for i in range(0, len(texts), s.embed_batch):
        vectors += await deps.embedder.embed(texts[i:i + s.embed_batch], timeout=s.ingest_embed_timeout_s)
    if len(vectors) != len(chunks):
        raise ServiceError(500, "INGEST_FAILED", "embedding count mismatch")

    es_created = await deps.keyword.ensure_index()
    es_indexed = await deps.keyword.index_docs([c.es_doc() for c in chunks])
    qd_created = await deps.vector.ensure_collection()
    qdrant_upserted = await deps.vector.upsert([(point_id(c.chunk_id), v, c.qdrant_payload()) for c, v in zip(chunks, vectors)])

    for stmt in deps.ddl:
        await deps.graph.run(stmt, {}, timeout=60)
    rows = load_graph_seed(s.seed_dir)
    for name in INGEST_ORDER:
        await deps.graph.run(deps.statements[name], {"rows": rows[name]}, timeout=60)
    # graph_merged = MERGE 후 그래프에 있는 시드 노드 + 관계 수(멱등이면 몇 번 돌려도 같다)
    graph_merged = 0
    for label in GRAPH_LABELS:
        graph_merged += (await deps.graph.run(f"MATCH (n:{label}) RETURN count(n) AS c", {}, timeout=30))[0]["c"]
    for rel in GRAPH_RELS:
        graph_merged += (await deps.graph.run(f"MATCH ()-[r:{rel}]->() RETURN count(r) AS c", {}, timeout=30))[0]["c"]

    result = {"documents": documents, "chunks": len(chunks), "es_indexed": es_indexed,
              "qdrant_upserted": qdrant_upserted, "graph_merged": graph_merged}
    log(logger, logging.INFO, "ingest seed done", es_index_created=es_created, qdrant_collection_created=qd_created, **result)
    return result


async def warmup(deps: Deps) -> dict:
    """기동 직후 1회(백그라운드): 템플릿 4종을 없는 ID 로 한 번씩 실행해 Neo4j 실행 계획을 미리 만들고,
    ES 에 필터 질의를 한 번 보낸다. 임시 컨테이너 실측에서 템플릿별 첫 실행이 1~3초(계획 수립) 걸려
    툴 호출 5초 예산을 위협했기 때문이다. 실패는 무시하고 결과만 로그로 남긴다."""
    out: dict[str, str] = {}
    params = {"product_promotions": {"pid": "__warmup__", "at": "2026-01-01T00:00:00+09:00"},
              "category_promotions": {"cid": "__warmup__", "at": "2026-01-01T00:00:00+09:00"},
              "product_co_purchase": {"pid": "__warmup__"}, "brand_stores": {"bid": "__warmup__"}}
    for name, p in params.items():
        try:
            await deps.graph.run(deps.statements[name], p, timeout=30)
            out[name] = "ok"
        except Exception as e:  # noqa: BLE001
            out[name] = f"error: {type(e).__name__}"
    try:
        await deps.keyword.search("warmup", 1, {"doc_type": "policy", "tags": ["warmup"]})
        out["elasticsearch"] = "ok"
    except Exception as e:  # noqa: BLE001
        out["elasticsearch"] = f"error: {type(e).__name__}"
    log(logger, logging.INFO, "warmup done", **out)
    return out


async def health(deps: Deps) -> dict:
    async def probe(coro) -> str:
        try:
            await asyncio.wait_for(coro, timeout=3)
            return "ok"
        except Exception as e:  # noqa: BLE001
            return f"error: {type(e).__name__}"

    es, qd, neo = await asyncio.gather(probe(deps.keyword.ping()), probe(deps.vector.ping()), probe(deps.graph.ping()))
    # 키 이름은 계약(retrieval.yaml Health) 그대로 둔다. Azure 백엔드에서는 elasticsearch·qdrant = AI Search 인덱스,
    # neo4j = PostgreSQL+AGE 그래프 상태를 뜻한다(W3-P3-01 §4.5 호환 규칙).
    return {"elasticsearch": es, "qdrant": qd, "neo4j": neo}
