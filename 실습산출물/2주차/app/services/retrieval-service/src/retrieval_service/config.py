"""설정 — 모두 환경 변수로 받는다(R-3: 비밀 값은 repr·로그에 나오지 않게 repr=False)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# src/retrieval_service/config.py → parents[4] = 실습산출물/1주차/app
_APP_DIR = Path(__file__).resolve().parents[4]


def _env(name: str, default: str) -> str:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


@dataclass(frozen=True)
class Settings:
    ai_gateway_url: str = "http://ai-gateway.ai:4000"
    litellm_master_key: str = field(default="", repr=False)
    embed_model: str = "embed"
    embed_dim: int = 1024
    embed_batch: int = 16
    es_url: str = "http://elasticsearch.data:9200"
    es_index: str = "kb-v1"
    es_alias: str = "kb"
    qdrant_url: str = "http://qdrant.data:6333"
    qdrant_alias: str = "kb"
    neo4j_uri: str = "bolt://neo4j.data:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = field(default="", repr=False)
    neo4j_database: str = "neo4j"
    rrf_k: int = 60
    hybrid_candidates: int = 20
    # 시간 예산(아키텍처 §4.2): 툴 호출 1회 5초 = embed 4초 포함. 저장소 호출은 그 안에서 끝나야 한다.
    embed_timeout_s: float = 4.0
    search_timeout_s: float = 4.5
    graph_timeout_s: float = 4.0
    ingest_embed_timeout_s: float = 120.0
    chunk_max_chars: int = 800
    snippet_chars: int = 200
    graph_max_entities: int = 3
    seed_dir: Path = _APP_DIR / "data" / "seed"
    platform_data_dir: Path = _APP_DIR / "platform" / "data"
    # 고정 시계(데이터설계서 §5.3 D-7). 비우면 요청 시각. 예: 2026-11-14T12:00:00+09:00
    fixed_now: str = ""
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            ai_gateway_url=_env("AI_GATEWAY_URL", d.ai_gateway_url).rstrip("/"),
            litellm_master_key=_env("LITELLM_MASTER_KEY", ""),
            embed_model=_env("EMBED_MODEL", d.embed_model),
            embed_dim=_int("EMBED_DIM", d.embed_dim),
            embed_batch=_int("EMBED_BATCH", d.embed_batch),
            es_url=_env("ES_URL", d.es_url),
            es_index=_env("ES_INDEX", d.es_index),
            es_alias=_env("ES_ALIAS", d.es_alias),
            qdrant_url=_env("QDRANT_URL", d.qdrant_url),
            qdrant_alias=_env("QDRANT_ALIAS", d.qdrant_alias),
            neo4j_uri=_env("NEO4J_URI", d.neo4j_uri),
            neo4j_user=_env("NEO4J_USER", d.neo4j_user),
            neo4j_password=_env("NEO4J_PASSWORD", ""),
            neo4j_database=_env("NEO4J_DATABASE", d.neo4j_database),
            rrf_k=_int("RRF_K", d.rrf_k),
            hybrid_candidates=_int("HYBRID_CANDIDATES", d.hybrid_candidates),
            embed_timeout_s=_float("EMBED_TIMEOUT_S", d.embed_timeout_s),
            search_timeout_s=_float("SEARCH_TIMEOUT_S", d.search_timeout_s),
            graph_timeout_s=_float("GRAPH_TIMEOUT_S", d.graph_timeout_s),
            ingest_embed_timeout_s=_float("INGEST_EMBED_TIMEOUT_S", d.ingest_embed_timeout_s),
            chunk_max_chars=_int("CHUNK_MAX_CHARS", d.chunk_max_chars),
            snippet_chars=_int("SNIPPET_CHARS", d.snippet_chars),
            graph_max_entities=_int("GRAPH_MAX_ENTITIES", d.graph_max_entities),
            seed_dir=Path(_env("SEED_DIR", str(d.seed_dir))),
            platform_data_dir=Path(_env("PLATFORM_DATA_DIR", str(d.platform_data_dir))),
            fixed_now=_env("FIXED_NOW", ""),
            log_level=_env("LOG_LEVEL", d.log_level),
        )
