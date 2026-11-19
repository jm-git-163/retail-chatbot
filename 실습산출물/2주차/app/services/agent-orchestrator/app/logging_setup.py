"""JSON 한 줄 로그(W1-P3-01 §7: ts·level·service·requestId·msg, 모델 호출은 alias·latency_ms·tokens)와 요청 ID contextvar."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

SERVICE = "agent-orchestrator"
REQUEST_ID_HEADER = "X-Request-Id"
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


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
            # 예외 메시지에는 접속 문자열·키가 섞일 수 있어 클래스 이름만 남긴다(R-3)
            out["error"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(out, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
    # 하위 라이브러리의 요청 단위 로그(헤더에 Authorization 이 있을 수 있음)는 줄인다(R-3)
    logging.getLogger("uvicorn.access").setLevel("WARNING")   # 요청 로그는 앱이 requestId 와 함께 남긴다
    for name in ("httpx", "httpcore", "openai"):
        logging.getLogger(name).setLevel("WARNING")


def log(logger: logging.Logger, level: int, msg: str, **fields) -> None:
    logger.log(level, msg, extra={"fields": fields})
