"""FastAPI — POST /agent/stream(SSE), GET /healthz (P3_설계/api/agent.yaml).

SSE 프레임(W1-P3-01 §6.1): `id: <n>` · `event: <type>` · `data: <StreamEvent JSON 한 줄>` + 빈 줄, 하트비트 `: ping`(15초).
이벤트는 그래프 노드가 get_stream_writer() 로 쓴 chat.yaml StreamEvent 그대로이고(stream_mode="custom" 하나만, 설계서 §7),
API 계층은 그래프 밖 예외·마감만 error 이벤트로 바꾼다. done 또는 error 를 보내면 스트림을 닫는다(그 뒤 이벤트 없음).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import timedelta
from typing import Any, AsyncIterator, Literal

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import spec
from .config import Settings
from .context import AgentError, Deps, new_ctx
from .graph import build_graph, initial_state, run_config
from .llm import openai_model_factory
from .logging_setup import REQUEST_ID_HEADER, configure_logging, log, request_id_var

logger = logging.getLogger("agent.api")
PING_S = 15.0


# ---------------------------------------------------------------- 요청 스키마(agent.yaml AgentRequest)
class HistoryTurn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: Literal["user", "assistant"]
    content: str
    product_ids: list[str] | None = None
    promotion_ids: list[str] | None = None


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    conversation_id: str
    message: str = Field(min_length=1)
    user_type: Literal["customer", "marketer"]
    channel: Literal["instagram", "web_banner"] | None = None
    tone: str | None = None
    length: Literal["short", "medium", "long"] | None = None
    pii_masked: bool = False
    history: list[HistoryTurn] = Field(default_factory=list, max_length=6)


# ---------------------------------------------------------------- SSE
def sse_frame(i: int, ev: dict) -> str:
    return f"id: {i}\nevent: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False, separators=(',', ':'))}\n\n"


def error_event(code: str, message: str, retryable: bool, request_id: str) -> dict:
    return {"type": "error", "code": code, "message": message, "retryable": retryable, "request_id": request_id}


async def agent_events(graph: Any, deps: Deps, req: AgentRequest, request_id: str) -> AsyncIterator[dict]:
    """그래프 이벤트 + 그래프 밖 오류. done/error 하나로 끝난다. None 은 하트비트 자리."""
    lim = spec.limits()
    ctx = new_ctx(deps, request_id, float(lim["deadline_s"]))
    request = {**req.model_dump(), "request_id": request_id,
               "deadline_at": (ctx.now + timedelta(seconds=lim["deadline_s"])).isoformat()}
    q: asyncio.Queue = asyncio.Queue()
    END = object()

    async def run() -> None:
        request_id_var.set(request_id)
        try:
            async with asyncio.timeout(float(lim["deadline_s"])) as cm:
                try:
                    async for ev in graph.astream(initial_state(request), run_config(ctx), stream_mode="custom"):
                        await q.put(ev)
                except TimeoutError:
                    if cm.expired():
                        raise
                    raise AgentError("내부 시간 초과") from None
        except TimeoutError:
            await q.put(error_event("UPSTREAM_TIMEOUT", f"종단 마감 {lim['deadline_s']}초 초과", True, request_id))
        except AgentError as e:
            log(logger, logging.WARNING, "agent_error", code=e.code, error=str(e)[:200])
            await q.put(error_event(e.code, str(e)[:300] or e.code, e.retryable, request_id))
        except GraphRecursionError:
            await q.put(error_event("INTERNAL", "그래프 반복 상한 초과", False, request_id))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.exception("graph_failure")
            await q.put(error_event("INTERNAL", f"내부 오류({type(e).__name__})", False, request_id))
        finally:
            await q.put(END)

    task = asyncio.create_task(run())
    try:
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=PING_S)
            except asyncio.TimeoutError:
                yield None
                continue
            if ev is END:
                # done 없이 그래프가 끝난 경우(있어서는 안 됨) — 계약상 done/error 하나로 끝내야 한다
                yield error_event("INTERNAL", "done 없이 종료", False, request_id)
                return
            yield ev
            if ev.get("type") in ("done", "error"):
                return
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


def create_app(deps: Deps | None = None) -> FastAPI:
    settings = deps.settings if deps else Settings.from_env()
    configure_logging(settings.log_level)
    app = FastAPI(title="agent-orchestrator", version="0.1.0")
    state: dict[str, Any] = {"graph": build_graph(), "deps": deps}

    def get_deps() -> Deps:
        if state["deps"] is None:
            state["deps"] = Deps(settings=settings, model_factory=openai_model_factory(settings),
                                 http=httpx.AsyncClient())
        return state["deps"]

    @app.middleware("http")
    async def request_id_mw(request: Request, call_next):
        rid = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        request.state.request_id = rid
        token = request_id_var.set(rid)
        try:
            resp = await call_next(request)
        finally:
            request_id_var.reset(token)
        resp.headers[REQUEST_ID_HEADER] = rid
        return resp

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError):
        rid = getattr(request.state, "request_id", "-")
        first = exc.errors()[0] if exc.errors() else {}
        msg = f"{'.'.join(str(x) for x in first.get('loc', []))}: {first.get('msg', '잘못된 요청')}"
        return JSONResponse(status_code=400, content={"code": "BAD_REQUEST", "message": msg[:300], "request_id": rid},
                            headers={REQUEST_ID_HEADER: rid})

    @app.exception_handler(StarletteHTTPException)
    async def http_problem(request: Request, exc: StarletteHTTPException):
        """본문 JSON 파싱 실패(400) 등도 agent.yaml 의 Problem 형식으로."""
        rid = getattr(request.state, "request_id", "-")
        code = "BAD_REQUEST" if exc.status_code == 400 else f"HTTP_{exc.status_code}"
        return JSONResponse(status_code=exc.status_code, content={"code": code, "message": str(exc.detail)[:300], "request_id": rid},
                            headers={REQUEST_ID_HEADER: rid})

    @app.post("/agent/stream")
    async def stream(req: AgentRequest, request: Request):
        rid = request.state.request_id
        deps_ = get_deps()
        log(logger, logging.INFO, "stream_start", user_type=req.user_type, history=len(req.history), pii_masked=req.pii_masked)

        async def body() -> AsyncIterator[str]:
            request_id_var.set(rid)
            i = 0
            async for ev in agent_events(state["graph"], deps_, req, rid):
                if ev is None:
                    yield ": ping\n\n"
                    continue
                yield sse_frame(i, ev)
                i += 1
            log(logger, logging.INFO, "stream_end", events=i)

        return StreamingResponse(body(), media_type="text/event-stream; charset=utf-8",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", REQUEST_ID_HEADER: rid})

    @app.get("/healthz")
    async def healthz(request: Request):
        """ai-gateway(/health/liveliness)·retrieval(/healthz)·catalog(/actuator/health/readiness) 연결.
        ai-gateway 가 안 되면 답을 만들 수 없어 503, 검색 서비스만 안 되면 degraded(근거 없이 '확인 필요'로 답한다)."""
        d = get_deps()
        s = d.settings
        checks = {"ai-gateway": f"{s.ai_gateway_url}/health/liveliness",
                  "retrieval-service": f"{s.retrieval_url}/healthz",
                  # 확인 필요: catalog-service(Spring) readiness 경로 — W1-P3-01 §7 은 /actuator/health/readiness
                  "catalog-service": f"{s.catalog_url}/actuator/health/readiness"}

        async def probe(url: str) -> bool:
            try:
                r = await d.http.get(url, timeout=2.0, headers={REQUEST_ID_HEADER: request.state.request_id})
                return r.status_code < 500
            except httpx.HTTPError:
                return False
        results = dict(zip(checks, await asyncio.gather(*(probe(u) for u in checks.values()))))
        if not results["ai-gateway"]:
            return JSONResponse(status_code=503, content={"code": "DEPENDENCY_UNAVAILABLE", "message": "ai-gateway 연결 실패",
                                                          "request_id": request.state.request_id})
        status = "ok" if all(results.values()) else "degraded"
        return {"status": status, **{k: ("ok" if v else "down") for k, v in results.items()}}

    return app
# 실행: uvicorn app.api:create_app --factory (모듈 import 만으로 설정·로깅을 건드리지 않게 팩토리로 둔다)
