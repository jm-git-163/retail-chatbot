"""설정 — 모두 환경 변수로 받는다(R-3: 비밀 값은 repr·로그에 나오지 않게 repr=False)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    # ai-gateway(LiteLLM) — OpenAI 호환 /v1 은 코드가 붙인다(retrieval-service 와 같은 규칙)
    ai_gateway_url: str = "http://ai-gateway.ai:4000"
    litellm_master_key: str = field(default="", repr=False)
    retrieval_url: str = "http://retrieval-service.app:8091"
    catalog_url: str = "http://catalog-service.app:8082"
    # 모델 별칭(W1-P3-01 §4.1). router·검색 단계 = chat-small, 생성 = chat-large
    chat_small_alias: str = "chat-small"
    chat_large_alias: str = "chat-large"
    # 브랜드 가이드 금지 표현 기본값(시드 brand_guide.json, TBD-02). 검색 결과의 "금지 표현:" 청크가 있으면 합친다
    forbidden_expressions: tuple[str, ...] = ("최저가", "무조건", "100% 만족", "역대급", "파격", "완판 임박", "단 하루")
    handoff_text: str = "상담원 연결: 고객센터 채팅 상담 또는 마이페이지 > 1:1 문의"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        fe = _env("FORBIDDEN_EXPRESSIONS", "")
        return cls(
            ai_gateway_url=_env("AI_GATEWAY_URL", d.ai_gateway_url).rstrip("/"),
            litellm_master_key=_env("LITELLM_MASTER_KEY", ""),
            retrieval_url=_env("RETRIEVAL_URL", d.retrieval_url).rstrip("/"),
            catalog_url=_env("CATALOG_URL", d.catalog_url).rstrip("/"),
            chat_small_alias=_env("CHAT_SMALL_ALIAS", d.chat_small_alias),
            chat_large_alias=_env("CHAT_LARGE_ALIAS", d.chat_large_alias),
            forbidden_expressions=tuple(x.strip() for x in fe.split(",") if x.strip()) or d.forbidden_expressions,
            handoff_text=_env("HANDOFF_TEXT", d.handoff_text),
            log_level=_env("LOG_LEVEL", d.log_level),
        )
