"""계약(P3_설계/api/*.yaml) 스키마 검사 — OpenAPI 3.0 components 를 JSON Schema(Draft 7)로 써서 검사한다.

OpenAPI 3.0 의 nullable 은 JSON Schema 에 없으므로 type 에 "null" 을 더해 바꾼다. discriminator·example 은 무시된다.
"""
from __future__ import annotations

import copy
from functools import lru_cache
from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from .paths import API_DIR


def _nullable(node):
    if isinstance(node, dict):
        out = {k: _nullable(v) for k, v in node.items()}
        if out.pop("nullable", False):
            if "type" in out:
                out["type"] = [out["type"], "null"] if isinstance(out["type"], str) else [*out["type"], "null"]
            if "enum" in out and None not in out["enum"]:
                out["enum"] = [*out["enum"], None]
        return out
    if isinstance(node, list):
        return [_nullable(x) for x in node]
    return node


@lru_cache(maxsize=None)
def _components(name: str) -> dict:
    doc = yaml.safe_load(Path(API_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    return _nullable(copy.deepcopy(doc.get("components", {})))


def errors(api: str, schema: str, obj) -> list[str]:
    """api = chat·catalog·retrieval, schema = components.schemas 이름. 위반 메시지 목록."""
    root = {"$ref": f"#/components/schemas/{schema}", "components": _components(api)}
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '$'}: {e.message}"
            for e in Draft7Validator(root).iter_errors(obj)]


def event_errors(events: list[dict]) -> list[str]:
    """스트림 이벤트를 chat.yaml StreamEvent 로 검사(테스트가 붙인 _ 키는 뺀다)."""
    out = []
    for i, e in enumerate(events):
        clean = {k: v for k, v in e.items() if not k.startswith("_")}
        if e.get("_event") and e.get("_event") != e.get("type"):
            out.append(f"#{i} SSE event 이름 {e.get('_event')} ≠ type {e.get('type')}")
        out += [f"#{i}({e.get('type')}) {m}" for m in errors("chat", "StreamEvent", clean)]
    return out
