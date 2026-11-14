"""기계 정본 읽기 — app/graph_spec.json·app/tools/contracts/*.json 은 P3_설계 원본의 사본이다.
사본이 원본과 같은지는 tests/test_spec_sync.py 가 검사한다(다르면 실패)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).resolve().parent
SPEC_PATH = _HERE / "graph_spec.json"
CONTRACTS_DIR = _HERE / "tools" / "contracts"


@lru_cache(maxsize=1)
def graph_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def tool_contracts() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(CONTRACTS_DIR.glob("*.json")) if p.stem != "error.schema"}


@lru_cache(maxsize=1)
def error_schema() -> dict:
    return json.loads((CONTRACTS_DIR / "error.schema.json").read_text(encoding="utf-8"))


def limits() -> dict:
    return graph_spec()["limits"]


def node(name: str) -> dict:
    return graph_spec()["nodes"][name]


def workers() -> list[str]:
    return [n for n, v in graph_spec()["nodes"].items() if v["kind"] == "worker"]


def event_intent(state_intent: str | None, classified: str | None) -> str | None:
    """graph_spec.event_intent_map(설계서 §7.2) — clarify 는 분류값(classified_intent)으로 바꾼다."""
    v = graph_spec()["event_intent_map"].get(state_intent or "", state_intent)
    return classified if v == "$classified_intent" else v


def http_retryable() -> dict[str, bool]:
    """error.schema.json x-http-mapping 에서 code → retryable(코드마다 값 하나, 설계 검사 T1)."""
    return {m["code"]: m["retryable"] for m in error_schema()["x-http-mapping"]}
