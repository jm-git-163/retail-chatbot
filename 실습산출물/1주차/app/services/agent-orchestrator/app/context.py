"""요청 단위 실행 문맥 — 그래프 노드는 config["configurable"]["ctx"] 로 받는다(체크포인터 없음, thread_id = request_id).

ModelFactory 를 바꿔 끼우면 단위 테스트가 가짜 ChatModel 을 쓴다(네트워크 없음).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol

import httpx
from langchain_core.language_models.chat_models import BaseChatModel

from .config import Settings

KST = timezone(timedelta(hours=9))


class ModelFactory(Protocol):
    def __call__(self, *, role: str, alias: str, timeout: float, request_id: str) -> BaseChatModel: ...


# ---------------------------------------------------------------- API 계층이 error 이벤트로 바꾸는 예외(W1-P3-01 §4.4, 설계서 §4)
class AgentError(Exception):
    code = "INTERNAL"
    retryable = False


class LLMUnavailable(AgentError):
    """router 실패(8초 초과·JSON 파싱 실패) 또는 생성 첫 청크 전 실패."""
    code = "LLM_UNAVAILABLE"
    retryable = True


class LLMStreamInterrupted(AgentError):
    """생성 첫 청크 뒤 끊김 — 통과 단위는 이미 보냈다."""
    code = "LLM_STREAM_INTERRUPTED"
    retryable = True


@dataclass
class Deps:
    """프로세스 단위 의존성(앱 시작 때 한 번)."""
    settings: Settings
    model_factory: ModelFactory
    http: httpx.AsyncClient
    clock: Callable[[], float] = time.monotonic          # 예산 계산용(단조 시계)
    wall: Callable[[], datetime] = lambda: datetime.now(KST)   # 툴 at·active 판정용


@dataclass
class RequestCtx:
    request_id: str
    deps: Deps
    started: float
    deadline: float
    now: datetime
    category_cache: dict[str, Any] = field(default_factory=dict)

    @property
    def settings(self) -> Settings:
        return self.deps.settings

    def remaining(self) -> float:
        """종단 마감(90초)까지 남은 시간(초)."""
        return self.deadline - self.deps.clock()

    def model(self, role: str, alias: str, timeout: float) -> BaseChatModel:
        return self.deps.model_factory(role=role, alias=alias, timeout=max(0.1, timeout), request_id=self.request_id)


def new_ctx(deps: Deps, request_id: str, deadline_s: float) -> RequestCtx:
    t0 = deps.clock()
    return RequestCtx(request_id=request_id, deps=deps, started=t0, deadline=t0 + deadline_s, now=deps.wall())


def ctx_of(config: dict) -> RequestCtx:
    return config["configurable"]["ctx"]
