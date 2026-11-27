"""ai-gateway(LiteLLM) 모델 연결 — 설계서 §10 "모델 연결".

ChatOpenAI 필드는 설치본 langchain-openai 1.7.3 model_fields 로 확인했다:
  base_url(alias of openai_api_base)·api_key(alias of openai_api_key)·timeout(alias of request_timeout)·max_retries·
  stream_usage·default_headers·extra_body.
요청 ID 전파(W1-P3-01 §3.3): 헤더 X-Request-Id + 본문 metadata.request_id(extra_body 로 본문에 합쳐진다).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from .config import Settings
from .logging_setup import log

logger = logging.getLogger("agent.llm")


def openai_model_factory(settings: Settings):
    """실서비스용 ModelFactory. 폴백(chat-large → chat-small)은 LiteLLM 이 한다(max_retries=0)."""

    def make(*, role: str, alias: str, timeout: float, request_id: str) -> BaseChatModel:
        return ChatOpenAI(
            model=alias,
            base_url=f"{settings.ai_gateway_url}/v1",
            # 키가 비어 있으면 생성자가 실패하므로 자리표시 값을 넣는다(값은 로그에 남기지 않음, R-3)
            api_key=settings.litellm_master_key or "unset",
            timeout=timeout,
            max_retries=0,
            stream_usage=True,   # 확인 필요: LiteLLM 이 스트림 마지막 청크에 usage 를 보내는지(TBD-12) — 없으면 done.usage 토큰이 0
            temperature=0,
            default_headers={"X-Request-Id": request_id},
            extra_body={"metadata": {"request_id": request_id}},  # 확인 필요: LiteLLM JSON 로그에 남는 필드(TBD-10)
        )

    return make


def usage_of(msg: Any) -> dict:
    """AIMessage(Chunk).usage_metadata(input_tokens·output_tokens) → Usage 필드 이름."""
    um = getattr(msg, "usage_metadata", None) or {}
    return {"prompt_tokens": int(um.get("input_tokens", 0) or 0), "completion_tokens": int(um.get("output_tokens", 0) or 0)}


def model_name_of(msg: Any) -> str | None:
    md = getattr(msg, "response_metadata", None) or {}
    return md.get("model_name") or md.get("model")


def log_model_call(alias: str, role: str, t0: float, usage: dict, outcome: str) -> None:
    log(logger, logging.INFO, "model_call", alias=alias, role=role, latency_ms=int((time.perf_counter() - t0) * 1000),
        tokens=usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0), outcome=outcome)
