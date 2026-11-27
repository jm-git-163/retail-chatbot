"""색인 Job 진입점 — `python -m retrieval_service.ingest_cli`(W3-P3-01 §6.3 최소 권한).

Azure 에서는 질의 파드(retrieval-service, AI Search 읽기·PG 읽기 역할)와 색인 Job(retrieval-ingest, 쓰기 역할)을
서로 다른 서비스 계정·워크로드 ID 로 나눈다. 결과(건수)만 JSON 한 줄로 찍고, 실패하면 종료 코드 1.
"""
from __future__ import annotations

import asyncio
import json
import sys

from .app import build_real_deps
from .config import Settings
from .logging_setup import configure_logging
from .service import ingest_seed


async def _main() -> int:
    s = Settings.from_env()
    configure_logging(s.log_level)
    deps = build_real_deps(s)
    try:
        print(json.dumps(await ingest_seed(deps), ensure_ascii=False))
        return 0
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": type(e).__name__, "message": str(e)[:300]}, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        for name in ("keyword", "graph", "embedder"):
            closer = getattr(getattr(deps, name, None), "close", None)
            if closer:
                await closer()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
