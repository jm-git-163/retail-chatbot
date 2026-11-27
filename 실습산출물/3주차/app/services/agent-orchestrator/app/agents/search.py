"""워커 ① 검색 단계 — langchain.agents.create_agent + 공식 한도 미들웨어(설계서 §3.1 ①, §3.2 실측).

create_agent(model=chat-small, tools=[워커 툴], system_prompt=검색 지시 + entities,
             middleware=[ModelCallLimitMiddleware(run_limit=N+1, exit_behavior="end"),
                         ToolCallLimitMiddleware(run_limit=N, exit_behavior="continue")], name="<워커>_search")
를 astream(stream_mode="updates", config={"recursion_limit": 5N+6}) 로 돌리고 ToolMessage 만 읽는다.
모델의 최종 텍스트는 버리고 사용자에게 아무것도 보내지 않는다. response_format 은 쓰지 않는다.
15초(asyncio.wait_for)·GraphRecursionError·한도 초과 → 그때까지 모은 근거로 진행.

설계서 §10 은 "워커마다 한 번 만들어 재사용"이지만, 툴이 요청 ID·검색 단계 마감을 닫아 쥐어야 하고 모델에
요청별 X-Request-Id 헤더를 붙여야 해서 요청마다 만든다(그래프 자체는 앱 시작 때 한 번 컴파일).
시그니처 확인: 설치본 langchain 1.4.7 create_agent(model, tools, *, system_prompt, middleware, …, name, …),
ToolCallLimitMiddleware(*, tool_name, thread_limit, run_limit, exit_behavior), ModelCallLimitMiddleware(*, thread_limit, run_limit, exit_behavior).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphRecursionError

from .. import spec
from ..context import RequestCtx
from ..logging_setup import log
from ..tools.evidence import Collected
from ..tools.http_tools import ToolClient
from .prompts import search_system_prompt

logger = logging.getLogger("agent.search")


@dataclass
class SearchResult:
    collected: Collected
    outcome: str            # ok | recursion_error | timeout | model_error
    tool_calls: list[dict]
    ms: int


async def run_search_stage(ctx: RequestCtx, worker: str, question: str, entities: dict) -> SearchResult:
    nd = spec.node(worker)
    n, m, rl = nd["tool_call_limit"], nd["model_call_limit"], nd["search_recursion_limit"]
    stage_s = min(float(nd["search_s"]), max(0.0, ctx.remaining()))
    t0 = ctx.deps.clock()
    tools = ToolClient(ctx, stage_deadline=t0 + stage_s)
    # 확인 필요: qwen2.5(chat-small)의 tool_calls 가 LiteLLM ollama_chat 경유로 OpenAI 형식으로 오는지(TBD-15, 실연동 전 미확인)
    model = ctx.model("search", ctx.settings.chat_small_alias, timeout=min(float(spec.limits()["tool_timeout_s"]), stage_s))
    agent = create_agent(
        model,
        tools=tools.langchain_tools(nd["tools"]),
        system_prompt=search_system_prompt(worker, entities, ctx.now.isoformat()),
        middleware=[ModelCallLimitMiddleware(run_limit=m, exit_behavior="end"),
                    ToolCallLimitMiddleware(run_limit=n, exit_behavior="continue")],
        name=f"{worker}_search",
    )
    col = Collected()

    async def consume() -> None:
        async for upd in agent.astream({"messages": [{"role": "user", "content": question}]},
                                       {"recursion_limit": rl}, stream_mode="updates"):
            for _node, u in (upd or {}).items():
                for msg in (u or {}).get("messages", []) if isinstance(u, dict) else []:
                    if isinstance(msg, ToolMessage):
                        col.add_tool_message(msg)       # 모은 근거는 예외·취소 뒤에도 col 에 남는다

    outcome = "ok"
    p0 = time.perf_counter()
    try:
        await asyncio.wait_for(consume(), timeout=max(0.05, stage_s))
    except GraphRecursionError:
        outcome = "recursion_error"
    except (asyncio.TimeoutError, TimeoutError):
        outcome = "timeout"
    except Exception as e:  # noqa: BLE001 — 검색 단계 모델 실패도 "그때까지 모은 근거로 진행"
        outcome = "model_error"
        log(logger, logging.WARNING, "search_model_error", worker=worker, error=type(e).__name__)
    ms = int((time.perf_counter() - p0) * 1000)
    log(logger, logging.INFO, "search_stage", worker=worker, outcome=outcome, alias=ctx.settings.chat_small_alias,
        latency_ms=ms, tool_calls=len(tools.calls), evidence=len(col.evidence), tool_errors=json.dumps(col.errors, ensure_ascii=False))
    return SearchResult(collected=col, outcome=outcome, tool_calls=tools.calls, ms=ms)
