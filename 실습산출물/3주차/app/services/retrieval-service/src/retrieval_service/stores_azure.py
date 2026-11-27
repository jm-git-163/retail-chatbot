"""Azure AI Search 어댑터 — ES(BM25, nori) + Qdrant(벡터) 두 저장소를 인덱스 1개로 대체한다(W3-P3-01 §4).

인덱스 `kb-v1` 한 문서 = 청크 1개 = 텍스트 필드(ko.lucene 분석기 + 동의어 맵) + 벡터 필드 content_vector(1024, HNSW cosine).
- 키 필드 `id` = uuid5(chunk_id) (Qdrant point id 와 같은 값). chunk_id(`POL-OMNI#제1조`)는 '#'·한글이 있어
  키 규칙(영문·숫자·'-'·'_'·'=')을 어기므로 키로 쓰지 않고 일반 필드로 둔다.
- 색인은 문서 1건 = 텍스트 + 벡터를 **한 번에**(`upload`) 쓴다 — 중간에 실패해도 벡터 없는 문서가 남지 않는다.
  service.ingest_seed 의 순서(ES 색인 → Qdrant upsert)는 그대로 두고, 키워드 쪽 index_docs 는 검사만 하고
  실제 쓰기는 벡터 쪽 upsert 가 페이로드(ES 필드 전부 포함) + 벡터로 한다(R1 검수 반영).
- 스키마(인덱스·동의어 맵) 생성은 manage_schema=True 일 때만. Azure 에서는 배포자가 만들고(deploy-azure.ps1),
  색인 Job 은 데이터 쓰기 역할(Search Index Data Contributor)만 가진다 — 서비스 설정 권한을 파드에 주지 않는다.
- 질의: split 모드 = 키워드 1회 + 벡터 1회(서비스 코드가 RRF) — 1·2주차 계약의 bm25_rank·vector_rank 보존.
        native 모드 = `search` + `vectorQueries` 한 번(서비스 측 RRF). 순위 분해는 응답에 없으므로 rank 는 null.
- 인증: 운영은 Entra 토큰(워크로드 ID, 스코프 https://search.azure.com/.default), 로컬 시험만 api-key.
REST 형식: learn.microsoft.com/azure/search/hybrid-search-how-to-query · vector-search-how-to-create-index · search-synonyms
(api-version 2026-04-01 = 공식 버전 목록의 최신 안정판, 2026-11-27 확인).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from .chunking import point_id
from .identity import SEARCH_SCOPE, TokenProvider
from .logging_setup import REQUEST_ID_HEADER, current_request_id

SELECT = "id,doc_id,chunk_id,title,body,doc_type,source,clause_no,tags,product_id,valid_from"
VECTOR_FIELD = "content_vector"
INDEX_BATCH = 100  # 한 번에 최대 1,000건·16MB(서비스 한도) — 벡터 1024차원이라 여유 있게 100
# simple 구문에서 연산자로 읽히는 문자 — ES multi_match 처럼 글자 그대로 찾도록 앞에 \ 를 붙인다
_SIMPLE_SPECIAL = set('+-&|!(){}[]^"~*?:\\/')


def escape_simple(q: str) -> str:
    return "".join("\\" + ch if ch in _SIMPLE_SPECIAL else ch for ch in q)


class SearchError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"azure search HTTP {status}: {message}")
        self.status = status


def odata_str(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def odata_filter(filters: dict | None) -> str | None:
    """filters → OData. doc_type = 정확히 일치, tags = 하나라도 일치(ES terms·Qdrant MatchAny 와 같은 의미).
    태그 구분자는 '|' — 태그 값에 쉼표·공백이 들어가도 안전하게(search.in 세 번째 인자)."""
    f = filters or {}
    parts: list[str] = []
    if f.get("doc_type"):
        parts.append(f"doc_type eq {odata_str(f['doc_type'])}")
    tags = [t for t in (f.get("tags") or []) if t]
    if tags:
        if any("|" in t for t in tags):
            raise ValueError("tag must not contain '|'")
        parts.append(f"tags/any(t: search.in(t, {odata_str('|'.join(tags))}, '|'))")
    return " and ".join(parts) or None


def to_search_doc(d: dict) -> dict:
    """ES 문서(chunking.Chunk.es_doc) → AI Search 문서. valid_from(yyyy-MM-dd) → KST 자정 DateTimeOffset."""
    doc = {k: v for k, v in d.items() if v is not None}
    doc["id"] = point_id(d["chunk_id"])
    vf = doc.get("valid_from")
    if vf and len(vf) == 10:
        doc["valid_from"] = f"{vf}T00:00:00+09:00"
    return doc


def from_search_doc(d: dict) -> dict:
    """응답 문서 → 서비스가 쓰는 모양(ES _source 와 같은 키). @search.* 와 id·null 은 버린다."""
    out = {k: v for k, v in d.items() if not k.startswith("@") and k != "id" and v is not None}
    vf = out.get("valid_from")
    if isinstance(vf, str) and "T" in vf:
        out["valid_from"] = vf[:10]
    return out


class AzureSearchClient:
    def __init__(self, endpoint: str, index: str, api_version: str, index_def_path: Path, synonyms_def_path: Path,
                 timeout: float, token: TokenProvider | None = None, api_key: str = "",
                 client: httpx.AsyncClient | None = None, manage_schema: bool = True):
        if not endpoint:
            raise ValueError("AZURE_SEARCH_ENDPOINT is required when SEARCH_BACKEND=azure")
        self.endpoint, self.index, self.api_version = endpoint.rstrip("/"), index, api_version
        self.index_def_path, self.synonyms_def_path, self.timeout = index_def_path, synonyms_def_path, timeout
        self._key = api_key
        # 토큰 공급자는 클라이언트당 1개(만료 5분 전까지 재사용). 요청마다 새로 만들면 매번 Entra 왕복 — R1 차단 1
        self._token = token or (None if api_key else TokenProvider(SEARCH_SCOPE))
        self.manage_schema = manage_schema
        self.client = client or httpx.AsyncClient()

    def __repr__(self) -> str:
        return f"AzureSearchClient(endpoint={self.endpoint!r}, index={self.index!r})"

    async def _headers(self) -> dict[str, str]:
        h = {REQUEST_ID_HEADER: current_request_id(), "Content-Type": "application/json"}
        if self._key:
            h["api-key"] = self._key
        else:
            h["Authorization"] = f"Bearer {await self._token.get()}"
        return h

    async def _call(self, method: str, path: str, body: Any = None, timeout: float | None = None,
                    ok: tuple[int, ...] = (200, 201, 204)) -> httpx.Response:
        r = await self.client.request(method, f"{self.endpoint}{path}", params={"api-version": self.api_version},
                                      json=body, headers=await self._headers(), timeout=timeout or self.timeout)
        if r.status_code not in ok:
            try:
                msg = r.json().get("error", {}).get("message", "")
            except Exception:  # noqa: BLE001
                msg = ""
            raise SearchError(r.status_code, msg[:200])
        return r

    async def query(self, body: dict, timeout: float | None = None) -> list[dict]:
        r = await self._call("POST", f"/indexes/{self.index}/docs/search", body, timeout)
        return [from_search_doc(d) for d in r.json().get("value", [])]

    # ── 질의 3종 ──
    async def keyword(self, query: str, size: int, filters: dict | None) -> list[dict]:
        body = {"search": escape_simple(query), "searchFields": "title,body", "queryType": "simple", "searchMode": "any",
                "top": size, "select": SELECT}
        if (f := odata_filter(filters)):
            body["filter"] = f
        return await self.query(body)

    async def vector(self, vector: list[float], limit: int, filters: dict | None) -> list[dict]:
        body = {"vectorQueries": [{"kind": "vector", "vector": vector, "k": limit, "fields": VECTOR_FIELD}],
                "top": limit, "select": SELECT}
        if (f := odata_filter(filters)):
            body["filter"] = f  # 벡터 질의의 필터 기본 모드 = preFilter(서비스 기본값)
        return await self.query(body)

    async def hybrid(self, query: str, vector: list[float], size: int, k: int, filters: dict | None) -> list[dict]:
        body = {"search": escape_simple(query), "searchFields": "title,body", "queryType": "simple", "searchMode": "any",
                "vectorQueries": [{"kind": "vector", "vector": vector, "k": k, "fields": VECTOR_FIELD}],
                "top": size, "select": SELECT}
        if (f := odata_filter(filters)):
            body["filter"] = f
        return await self.query(body)

    # ── 스키마·색인 ──
    async def ensure_index(self) -> bool:
        if not self.manage_schema:
            return False  # 스키마는 배포자가 만든다(Azure). 색인 Job 은 데이터만 쓴다
        # 동의어 맵은 매번 갱신(만들거나 덮어쓰기) — 사전을 고친 뒤 인덱스가 이미 있어도 반영되게(R1)
        syn = json.loads(self.synonyms_def_path.read_text(encoding="utf-8"))
        await self._call("PUT", f"/synonymmaps/{syn['name']}", syn, timeout=30)
        r = await self._call("GET", f"/indexes/{self.index}", ok=(200, 404), timeout=30)
        if r.status_code == 200:
            return False
        idx = json.loads(self.index_def_path.read_text(encoding="utf-8"))
        idx["name"] = self.index
        await self._call("PUT", f"/indexes/{self.index}", idx, timeout=60)
        return True

    async def upload(self, docs: list[dict]) -> int:
        """문서 전체를 한 번에 쓴다(upload = 같은 키면 통째로 교체 → 멱등, 남는 옛 필드 없음)."""
        n = 0
        for i in range(0, len(docs), INDEX_BATCH):
            part = [{"@search.action": "upload", **d} for d in docs[i:i + INDEX_BATCH]]
            r = await self._call("POST", f"/indexes/{self.index}/docs/index", {"value": part}, timeout=60, ok=(200, 207))
            bad = [x.get("key") for x in r.json().get("value", []) if not x.get("status")]
            if bad:
                raise SearchError(207, f"{len(bad)} documents failed")
            n += len(part)
        return n

    async def ping(self) -> None:
        # 질의 권한(Search Index Data Reader)만으로 되는 가장 싼 호출
        await self._call("POST", f"/indexes/{self.index}/docs/search", {"search": "*", "top": 0}, timeout=2)

    async def close(self) -> None:
        await self.client.aclose()


class AzureKeywordStore:
    """KeywordStore 구현(ES 대체)."""

    def __init__(self, c: AzureSearchClient):
        self.c = c

    async def search(self, query: str, size: int, filters: dict | None) -> list[dict]:
        return await self.c.keyword(query, size, filters)

    async def ensure_index(self) -> bool:
        return await self.c.ensure_index()

    async def index_docs(self, docs: list[dict]) -> int:
        """검사만 한다(키·날짜 변환이 되는지). 실제 쓰기는 AzureVectorStore.upsert 가 텍스트+벡터를 한 번에."""
        for d in docs:
            to_search_doc(d)
        return len(docs)

    async def ping(self) -> None:
        await self.c.ping()

    async def close(self) -> None:
        await self.c.close()


class AzureVectorStore:
    """VectorStore 구현(Qdrant 대체) — 같은 인덱스의 content_vector 필드."""

    def __init__(self, c: AzureSearchClient):
        self.c = c

    async def search(self, vector: list[float], limit: int, filters: dict | None) -> list[dict]:
        return await self.c.vector(vector, limit, filters)

    async def ensure_collection(self) -> bool:
        return False  # 벡터 필드는 ensure_index 가 함께 만든다

    async def upsert(self, points: list[tuple[str, list[float], dict]]) -> int:
        docs = []
        for pid, vec, payload in points:
            d = to_search_doc(payload)  # 페이로드 = ES 문서 전부(chunking.Chunk.qdrant_payload)
            if d["id"] != pid:
                raise ValueError("point id must be uuid5(chunk_id)")
            d[VECTOR_FIELD] = vec
            docs.append(d)
        return await self.c.upload(docs)

    async def ping(self) -> None:
        await self.c.ping()

    async def hybrid(self, query: str, vector: list[float], size: int, k: int, filters: dict | None) -> list[dict]:
        return await self.c.hybrid(query, vector, size, k, filters)
