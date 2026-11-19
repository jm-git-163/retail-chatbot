"""저장소 어댑터 — ES(BM25)·Qdrant(벡터)·Neo4j(그래프)·AI Gateway(임베딩).

서비스 로직(service.py)은 아래 4개 인터페이스만 쓴다. 테스트는 같은 메서드를 가진 가짜 객체를 주입한다.
요청 ID 전파: ES = 요청별 `client.options(headers=...)`, 임베딩 = HTTP 헤더, Qdrant = httpx 요청 훅,
Neo4j = 트랜잭션 메타데이터(`Query(metadata=...)`).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Protocol

import httpx

from .logging_setup import REQUEST_ID_HEADER, current_request_id


class KeywordStore(Protocol):
    async def search(self, query: str, size: int, filters: dict | None) -> list[dict]: ...
    async def ensure_index(self) -> bool: ...
    async def index_docs(self, docs: list[dict]) -> int: ...
    async def ping(self) -> None: ...


class VectorStore(Protocol):
    async def search(self, vector: list[float], limit: int, filters: dict | None) -> list[dict]: ...
    async def ensure_collection(self) -> bool: ...
    async def upsert(self, points: list[tuple[str, list[float], dict]]) -> int: ...
    async def ping(self) -> None: ...


class GraphStore(Protocol):
    async def run(self, statement: str, params: dict | None = None, timeout: float | None = None) -> list[dict]: ...
    async def ping(self) -> None: ...


class Embedder(Protocol):
    async def embed(self, texts: list[str], timeout: float) -> list[list[float]]: ...


# ── Elasticsearch ───────────────────────────────────────────────────────────────

def es_filter_clauses(filters: dict | None) -> list[dict]:
    """filters → ES bool.filter. doc_type = 정확히 일치, tags = 하나라도 일치(terms)."""
    f = filters or {}
    out: list[dict] = []
    if f.get("doc_type"):
        out.append({"term": {"doc_type": f["doc_type"]}})
    if f.get("tags"):
        out.append({"terms": {"tags": list(f["tags"])}})
    return out


def es_query(query: str, filters: dict | None) -> dict:
    # multi_match(best_fields 기본) — title·body 둘 다 ko_text 분석기(es-index-kb.json)
    return {"bool": {"must": [{"multi_match": {"query": query, "fields": ["title", "body"]}}],
                     "filter": es_filter_clauses(filters)}}


class EsKeywordStore:
    def __init__(self, url: str, index: str, alias: str, index_def_path: Path, timeout: float):
        from elasticsearch import AsyncElasticsearch

        self.index, self.alias, self.index_def_path, self.timeout = index, alias, index_def_path, timeout
        # max_retries=0: 툴 호출 5초 예산 안에서 재시도로 시간을 두 배 쓰지 않는다(아키텍처 §4.2)
        self.client = AsyncElasticsearch(url, request_timeout=timeout, max_retries=0, retry_on_timeout=False)

    def _c(self, timeout: float | None = None):
        return self.client.options(headers={REQUEST_ID_HEADER: current_request_id()},
                                   request_timeout=timeout or self.timeout)

    async def search(self, query: str, size: int, filters: dict | None) -> list[dict]:
        r = await self._c().search(index=self.alias, query=es_query(query, filters), size=size,
                                   source=["doc_id", "chunk_id", "title", "body", "doc_type", "source", "clause_no", "tags"])
        return [h["_source"] for h in r["hits"]["hits"]]

    async def ensure_index(self) -> bool:
        c = self._c(30)
        if await c.indices.exists_alias(name=self.alias):
            return False
        if await c.indices.exists(index=self.index):
            await c.indices.put_alias(index=self.index, name=self.alias)
            return False
        body = json.loads(self.index_def_path.read_text(encoding="utf-8"))  # 파일 그대로(설명 키 없음)
        await c.indices.create(index=self.index, settings=body["settings"], mappings=body["mappings"],
                               aliases=body.get("aliases") or {self.alias: {}})
        return True

    async def index_docs(self, docs: list[dict]) -> int:
        from elasticsearch.helpers import async_bulk

        actions = [{"_op_type": "index", "_index": self.alias, "_id": d["chunk_id"], "_source": d} for d in docs]
        ok, _errors = await async_bulk(self._c(60), actions, refresh="wait_for")  # raise_on_error 기본 True
        return int(ok)

    async def ping(self) -> None:
        await self._c(2).cluster.health()

    async def close(self) -> None:
        await self.client.close()


# ── Qdrant ──────────────────────────────────────────────────────────────────────

def qdrant_filter(filters: dict | None):
    from qdrant_client import models

    f = filters or {}
    must = []
    if f.get("doc_type"):
        must.append(models.FieldCondition(key="doc_type", match=models.MatchValue(value=f["doc_type"])))
    if f.get("tags"):
        must.append(models.FieldCondition(key="tags", match=models.MatchAny(any=list(f["tags"]))))
    return models.Filter(must=must) if must else None


async def _qdrant_request_id_hook(request: httpx.Request) -> None:
    request.headers[REQUEST_ID_HEADER] = current_request_id()


class QdrantVectorStore:
    def __init__(self, url: str, alias: str, def_path: Path, timeout: float):
        from qdrant_client import AsyncQdrantClient

        self.alias, self.def_path, self.timeout = alias, def_path, timeout
        # 확인 필요: qdrant-client 문서에 없는 경로 — 생성자 **kwargs 가 httpx.AsyncClient 로 그대로 넘어가는 것을
        # 1.12.2 소스(AsyncQdrantRemote._rest_args → AsyncApiClient → httpx.AsyncClient)에서 확인. httpx event_hooks 는 httpx 공식 기능
        self.client = AsyncQdrantClient(url=url, timeout=max(1, int(round(timeout))),
                                        event_hooks={"request": [_qdrant_request_id_hook]})

    async def search(self, vector: list[float], limit: int, filters: dict | None) -> list[dict]:
        r = await self.client.query_points(collection_name=self.alias, query=vector, limit=limit,
                                           query_filter=qdrant_filter(filters), with_payload=True)
        return [dict(p.payload or {}) for p in r.points]

    async def ensure_collection(self) -> bool:
        from qdrant_client import models

        spec = json.loads(self.def_path.read_text(encoding="utf-8"))
        name = spec["collection_name"]
        aliases = await self.client.get_aliases()
        if any(a.alias_name == self.alias for a in aliases.aliases):
            return False
        created = False
        if not await self.client.collection_exists(name):
            v = spec["collection"]["vectors"]
            await self.client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(size=v["size"], distance=models.Distance(v["distance"])))
            for idx in spec.get("payload_indexes", []):
                await self.client.create_payload_index(collection_name=name, field_name=idx["field_name"],
                                                       field_schema=models.PayloadSchemaType(idx["field_schema"]))
            created = True
        ops = [models.CreateAliasOperation(**a) for a in spec["alias"]["actions"]]
        await self.client.update_collection_aliases(change_aliases_operations=ops)
        return created

    async def upsert(self, points: list[tuple[str, list[float], dict]], batch: int = 64) -> int:
        from qdrant_client import models

        n = 0
        for i in range(0, len(points), batch):
            part = [models.PointStruct(id=pid, vector=vec, payload=payload) for pid, vec, payload in points[i:i + batch]]
            # 별칭(kb)으로 쓰기 — 확인 필요: 쓰기 API 의 별칭 지원은 공식 문서 문구로 확인하지 못함(임시 컨테이너 실측 대상)
            await self.client.upsert(collection_name=self.alias, points=part, wait=True)
            n += len(part)
        return n

    async def ping(self) -> None:
        await self.client.get_collections()

    async def close(self) -> None:
        await self.client.close()


# ── Neo4j ───────────────────────────────────────────────────────────────────────

def _neo4j_value(v: Any) -> Any:
    """neo4j.time.Date 등 → ISO 문자열, 목록은 재귀."""
    if isinstance(v, list):
        return [_neo4j_value(x) for x in v]
    if hasattr(v, "iso_format"):
        return v.iso_format()
    return v


class Neo4jGraphStore:
    def __init__(self, uri: str, user: str, password: str, database: str, timeout: float):
        from neo4j import AsyncGraphDatabase

        self.database, self.timeout = database, timeout
        self.driver = AsyncGraphDatabase.driver(uri, auth=(user, password), connection_timeout=timeout)

    async def run(self, statement: str, params: dict | None = None, timeout: float | None = None) -> list[dict]:
        from neo4j import Query

        q = Query(statement, metadata={"requestId": current_request_id()}, timeout=timeout or self.timeout)
        res = await self.driver.execute_query(q, params or {}, database_=self.database)
        return [{k: _neo4j_value(v) for k, v in rec.data().items()} for rec in res.records]

    async def ping(self) -> None:
        await asyncio.wait_for(self.driver.verify_connectivity(), timeout=2)

    async def close(self) -> None:
        await self.driver.close()


# ── 임베딩(AI Gateway, OpenAI 호환 /v1/embeddings) ─────────────────────────────

class EmbeddingError(RuntimeError):
    pass


class GatewayEmbedder:
    def __init__(self, base_url: str, api_key: str, model: str, dim: int, client: httpx.AsyncClient | None = None):
        self.url = f"{base_url}/v1/embeddings"
        self.model, self.dim = model, dim
        self._key = api_key
        self.client = client or httpx.AsyncClient()

    async def embed(self, texts: list[str], timeout: float) -> list[list[float]]:
        if not texts:
            return []
        rid = current_request_id()
        headers = {REQUEST_ID_HEADER: rid, "Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        # 확인 필요: LiteLLM 이 /v1/embeddings 본문의 metadata.request_id 를 로그에 남기는지(아키텍처 TBD-10)
        body = {"model": self.model, "input": texts, "metadata": {"request_id": rid}}
        r = await self.client.post(self.url, json=body, headers=headers, timeout=timeout)
        if r.status_code != 200:
            raise EmbeddingError(f"embeddings HTTP {r.status_code}")
        data = sorted(r.json()["data"], key=lambda d: d["index"])  # OpenAI 형식: data[].index·embedding
        vecs = [d["embedding"] for d in data]
        if len(vecs) != len(texts) or any(len(v) != self.dim for v in vecs):
            raise EmbeddingError(f"embeddings shape mismatch (want {len(texts)}x{self.dim})")
        return vecs

    async def close(self) -> None:
        await self.client.aclose()
