"""스트림 호출·답변 문장 판정 도우미. P-7: 문장 일치가 아니라 ID 집합·수치·이벤트 순서·필드값·금지 패턴으로 판정한다."""
from __future__ import annotations

import re
import uuid

import httpx

from .sse import StreamResult, stream_post

Q_S1 = "여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘"
Q_S3_OMNI = "온라인에서 산 걸 매장에서 반품할 수 있어?"
Q_S4_P1023 = "P-1023 린넨 셔츠, 여름 세일 20% 넣어서 인스타 캡션 3개"
S4_OPTS = {"user_type": "marketer", "channel": "instagram", "tone": "산뜻", "length": "short"}

PROMO_ID_RX = re.compile(r"PR-\d{4}-[0-9A-Z]+")
PRODUCT_ID_RX = re.compile(r"P-\d{4}")
HANGUL_RX = re.compile(r"[가-힣]")


def agent_stream(client: httpx.Client, base: str, message: str, request_id: str, user_type: str = "customer",
                 deadline_s: float = 95.0, **extra) -> StreamResult:
    """agent-orchestrator POST /agent/stream. agent.yaml AgentRequest 는 conversation_id 가 필수라 테스트용 값을 넣는다."""
    body = {"conversation_id": f"it-{uuid.uuid4().hex[:12]}", "message": message, "user_type": user_type, **extra}
    return stream_post(client, f"{base}/agent/stream", body, {"X-Request-Id": request_id}, deadline_s)


def chat_stream(client: httpx.Client, base: str, message: str, request_id: str | None = None, user_type: str = "customer",
                conversation_id: str | None = None, deadline_s: float = 95.0, **extra) -> StreamResult:
    """chat-service(또는 api-gateway 경유) POST /api/chat/stream."""
    body = {"message": message, "user_type": user_type, **extra}
    if conversation_id:
        body["conversation_id"] = conversation_id
    headers = {"X-Request-Id": request_id} if request_id else {}
    return stream_post(client, f"{base}/api/chat/stream", body, headers, deadline_s)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def won_amounts(text: str) -> set[int]:
    """'45,000원'·'45000 원'·'2만 원' → 원 단위 정수 집합."""
    out = {int(m.group(1).replace(",", "")) for m in re.finditer(r"(\d{1,3}(?:,\d{3})+|\d+)\s*원", text)}
    out |= {int(m.group(1)) * 10000 for m in re.finditer(r"(\d+)\s*만\s*원", text)}
    return out


def percents(text: str) -> set[int]:
    return {int(m.group(1)) for m in re.finditer(r"(\d+)\s*%", text)}


def mentions_promo(text: str, promo_id: str, promo_name: str) -> bool:
    return promo_id in text or (bool(promo_name) and promo_name in text)
