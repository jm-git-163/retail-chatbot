"""FastAPI 앱 — 계약 P3_설계/api/retrieval.yaml(정본)."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings
from .cypher import load_ddl, load_statements
from .entities import EntityDictionary
from .logging_setup import REQUEST_ID_HEADER, configure_logging, current_request_id, log, request_id_var
from .service import Deps, ServiceError, graph_search, health, hybrid_search, ingest_seed, warmup

logger = logging.getLogger("retrieval_service")
DocType = Literal["policy", "faq", "brand_guide", "product"]


class Filters(BaseModel):
    doc_type: DocType | None = None
    tags: list[str] | None = None


class HybridRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)
    candidates: int | None = Field(default=None, ge=1, le=100, description="미지정 시 설정 HYBRID_CANDIDATES(기본 20)")
    filters: Filters | None = None


class GraphRequest(BaseModel):
    query: str = Field(min_length=1)
    at: datetime | None = None


def problem(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message, "request_id": current_request_id()},
                        headers={REQUEST_ID_HEADER: current_request_id()})


class RequestIdMiddleware:
    """X-Request-Id 를 받거나 만들어 contextvar(로그 requestId)·응답 헤더에 넣고, 접근 로그를 JSON 으로 남긴다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        rid = (hdrs.get(REQUEST_ID_HEADER.lower()) or "").strip()[:128] or uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", rid.encode("latin-1", "replace")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            log(logger, logging.INFO, "request", method=scope.get("method"), path=scope.get("path"),
                status=status["code"], latency_ms=round((time.perf_counter() - start) * 1000, 1))
            request_id_var.reset(token)


def build_real_deps(settings: Settings) -> Deps:
    from .stores import EsKeywordStore, GatewayEmbedder, Neo4jGraphStore, QdrantVectorStore

    pd = settings.platform_data_dir
    return Deps(
        settings=settings,
        keyword=EsKeywordStore(settings.es_url, settings.es_index, settings.es_alias, pd / "es-index-kb.json",
                               settings.search_timeout_s),
        vector=QdrantVectorStore(settings.qdrant_url, settings.qdrant_alias, pd / "qdrant-kb.json", settings.search_timeout_s),
        graph=Neo4jGraphStore(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password, settings.neo4j_database,
                              settings.graph_timeout_s),
        embedder=GatewayEmbedder(settings.ai_gateway_url, settings.litellm_master_key, settings.embed_model, settings.embed_dim),
        entities=EntityDictionary.from_seed(settings.seed_dir),
        statements=load_statements(pd),
        ddl=load_ddl(pd),
    )


def create_app(deps: Deps | None = None, settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.deps is None:
            s = settings or Settings.from_env()
            configure_logging(s.log_level)
            app.state.deps = build_real_deps(s)
            log(logger, logging.INFO, "startup", settings=repr(s))  # repr 은 비밀 필드를 뺀다
            app.state.warmup_task = asyncio.create_task(warmup(app.state.deps))
        yield
        for name in ("keyword", "vector", "graph", "embedder"):
            closer = getattr(getattr(app.state.deps, name, None), "close", None)
            if closer:
                try:
                    await closer()
                except Exception:  # noqa: BLE001
                    pass

    app = FastAPI(title="retrieval-service", version="0.1.0", lifespan=lifespan)
    app.state.deps = deps
    app.state.ingest_lock = asyncio.Lock()
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", []))
        return problem(400, "BAD_REQUEST", f"{loc}: {first.get('msg', 'invalid request')}")

    @app.exception_handler(ServiceError)
    async def _service(_: Request, exc: ServiceError):
        return problem(exc.status, exc.code, exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        return problem(exc.status_code, "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log(logger, logging.ERROR, "unhandled error", reason=type(exc).__name__)
        return problem(500, "INTERNAL_ERROR", type(exc).__name__)

    @app.post("/search/hybrid")
    async def search_hybrid(req: HybridRequest, request: Request):
        f = req.filters.model_dump(exclude_none=True) if req.filters else None
        return await hybrid_search(request.app.state.deps, req.query, req.top_k, req.candidates, f)

    @app.post("/search/graph")
    async def search_graph(req: GraphRequest, request: Request):
        return await graph_search(request.app.state.deps, req.query, req.at)

    @app.post("/ingest/seed")
    async def ingest(request: Request):
        lock: asyncio.Lock = request.app.state.ingest_lock
        if lock.locked():
            return problem(409, "INGEST_IN_PROGRESS", "ingest already running")
        async with lock:
            try:
                return await ingest_seed(request.app.state.deps)
            except ServiceError:
                raise
            except Exception as e:  # noqa: BLE001
                log(logger, logging.ERROR, "ingest failed", reason=type(e).__name__)
                raise ServiceError(500, "INGEST_FAILED", f"ingest failed ({type(e).__name__})") from e

    @app.get("/healthz")
    async def healthz(request: Request):
        h = await health(request.app.state.deps)
        ups = [v == "ok" for v in h.values()]
        if not any(ups):
            return problem(503, "UNAVAILABLE", "all stores unavailable: " + ", ".join(f"{k}={v}" for k, v in h.items()))
        return {"status": "ok" if all(ups) else "degraded", **h}

    return app
