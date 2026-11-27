"""JSON 한 줄 로그(아키텍처 §관측: ts·level·service·requestId·msg)와 요청 ID contextvar."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

SERVICE = "retrieval-service"
REQUEST_ID_HEADER = "X-Request-Id"
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


def current_request_id() -> str:
    return request_id_var.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": SERVICE,
            "requestId": getattr(record, "requestId", None) or request_id_var.get(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            out.update(fields)
        if record.exc_info:
            # 예외 메시지에는 접속 문자열이 섞일 수 있어 클래스 이름만 남긴다(R-3)
            out["error"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(out, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
    # 접근 로그는 RequestIdMiddleware 가 JSON 으로 남긴다(중복 방지)
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False
    # 하위 라이브러리의 요청 단위 로그는 줄인다
    for name in ("elastic_transport", "httpx", "neo4j"):
        logging.getLogger(name).setLevel("WARNING")


def log(logger: logging.Logger, level: int, msg: str, **fields) -> None:
    logger.log(level, msg, extra={"fields": fields})
