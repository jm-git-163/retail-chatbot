"""공통 실행기 — 실제 그래프(app.graph.build_graph)를 가짜 LLM·가짜 HTTP 로 돌리고 이벤트·경로·최종 상태를 모은다.
기대값 대조(expect_errors)·이벤트 순서 규칙(event_rules)은 설계 검사 도구 app/tools/check_agent_graph.py 의 같은 이름 함수를 옮겼다."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from app import spec
from app.api import AgentRequest, agent_events
from app.context import new_ctx
from app.graph import build_graph, initial_state, run_config
from app.tools.http_tools import clear_category_cache

from .fakes import FakeLLMs, Upstream, make_deps

SERVICE_DIR = Path(__file__).resolve().parents[1]
WEEK_DIR = SERVICE_DIR.parents[2]                       # 실습산출물/1주차
P3 = WEEK_DIR / "P3_설계"
GRAPH = build_graph()


@pytest.fixture(autouse=True)
def _reset_caches():
    clear_category_cache()
    yield
    clear_category_cache()


@pytest.fixture
def patch_spec(monkeypatch):
    """graph_spec 값 하나를 바꿔 단언이 실제로 실패할 수 있는지(변조 시험) 본다. 테스트가 끝나면 되돌린다."""
    gs = spec.graph_spec()
    undo: list = []

    def setter(path: list[str], value):
        d = gs
        for k in path[:-1]:
            d = d[k]
        undo.append((d, path[-1], d[path[-1]]))
        d[path[-1]] = value          # 제자리 수정(노드가 쥔 dict 참조도 같은 값을 본다)
    yield setter
    for d, k, v in reversed(undo):
        d[k] = v


def request(message: str, user_type: str = "customer", **kw) -> dict:
    return {"conversation_id": "c-01", "message": message, "user_type": user_type, **kw}


def run_graph(llms: FakeLLMs, upstream: Upstream, req: dict, request_id: str = "req-test") -> dict:
    """그래프를 직접 돌린다(stream_mode custom + updates). 반환: events, path, final, trace, updates, error."""
    deps = make_deps(llms, upstream)

    async def go():
        ctx = new_ctx(deps, request_id, float(spec.limits()["deadline_s"]))
        r = AgentRequest(**req).model_dump()
        state = initial_state({**r, "request_id": request_id})
        path, events, trace, final, updates, err = [], [], [], {}, [], ""
        try:
            async for mode, chunk in GRAPH.astream(state, run_config(ctx), stream_mode=["updates", "custom"]):
                if mode == "updates":
                    for node, upd in chunk.items():
                        path.append(node)
                        if isinstance(upd, dict):
                            updates.append((node, set(upd)))
                            trace += upd.get("trace", [])
                            for k in ("loop_count", "variant_retries"):
                                if k in upd:
                                    final[k] = upd[k]
                else:
                    events.append(chunk)
            path.append("__end__" if path and path[-1] == "responder" else "?")
        except Exception as e:  # noqa: BLE001
            err = e
        await deps.http.aclose()
        return {"events": events, "path": path, "final": final, "trace": trace, "updates": updates, "error": err}
    return asyncio.run(go())


def run_api_events(llms: FakeLLMs, upstream: Upstream, req: dict, request_id: str = "req-api") -> list[dict]:
    """API 계층 이벤트(그래프 밖 오류 → error 이벤트 포함)."""
    deps = make_deps(llms, upstream)

    async def go():
        out = [ev async for ev in agent_events(GRAPH, deps, AgentRequest(**req), request_id) if ev is not None]
        await deps.http.aclose()
        return out
    return asyncio.run(go())


def scenario(sid: str) -> dict:
    return next(s for s in spec.graph_spec()["scenarios"] if s["id"] == sid)


def expect_errors(sid: str, exp: dict, r: dict) -> list[str]:
    """check_agent_graph.expect_errors 와 같은 판정(graph_spec scenarios[].expect)."""
    bad = []
    done = r["events"][-1] if r["events"] and r["events"][-1].get("type") == "done" else {}
    cits = [e for e in r["events"] if e.get("type") == "citation"]
    if "intent" in exp and done.get("intent") != exp["intent"]:
        bad.append(f"intent {done.get('intent')}")
    if "needs_check" in exp and done.get("needs_check") != exp["needs_check"]:
        bad.append(f"needs_check {done.get('needs_check')}")
    if "citations" in exp and len(done.get("citations", [])) != exp["citations"]:
        bad.append(f"citations {done.get('citations')}")
    if "citations_min" in exp and len(done.get("citations", [])) < exp["citations_min"]:
        bad.append(f"citations {done.get('citations')} < {exp['citations_min']}")
    if "citation_kinds" in exp and not set(exp["citation_kinds"]) <= {c.get("kind") for c in cits}:
        bad.append(f"citation kinds {[c.get('kind') for c in cits]}")
    if "loop_count" in exp and r["final"].get("loop_count", 0) != exp["loop_count"]:
        bad.append(f"loop_count {r['final'].get('loop_count', 0)}")
    if "retry_tool_calls" in exp:
        n = sum(t.get("tool_calls", 0) for t in r["trace"] if t.get("pass", 0) > 0)
        if n != exp["retry_tool_calls"]:
            bad.append(f"재생성 툴 호출 {n}")
    if "variants" in exp:
        got = [[v["variant"], v["status"]] for v in done.get("variants", [])]
        if got != exp["variants"]:
            bad.append(f"variants {got}")
    for v, sub in exp.get("variant_reasons", {}).items():
        reason = next((x.get("reason", "") for x in done.get("variants", []) if str(x["variant"]) == v), "")
        if sub not in reason:
            bad.append(f"안 {v} reason '{reason}'")
    if "warnings_contains" in exp and not any(exp["warnings_contains"] in w for w in done.get("warnings", [])):
        bad.append(f"warnings {done.get('warnings')}")
    return [f"{sid} {b}" for b in bad]


def event_rules(events: list[dict]) -> list[str]:
    """W1-P3-01 §6.1: done/error 정확히 1회·마지막, citation 은 마지막 token 뒤, token seq 증가(reset 뒤에는 이어서)."""
    bad = []
    types = [e.get("type") for e in events]
    ends = [t for t in types if t in ("done", "error")]
    if len(ends) != 1 or not types or types[-1] not in ("done", "error"):
        bad.append(f"끝 이벤트 {ends}")
    if "citation" in types and "token" in types[types.index("citation"):]:
        bad.append("citation 뒤 token")
    seqs = [e.get("seq") for e in events if e.get("type") == "token"]
    if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
        bad.append(f"token seq {seqs}")
    return bad


def _oas_to_js(x):
    if isinstance(x, list):
        return [_oas_to_js(v) for v in x]
    if not isinstance(x, dict):
        return x
    if "$ref" in x:
        return {"$ref": x["$ref"].replace("#/components/schemas/", "#/$defs/")}
    out = {k: _oas_to_js(v) for k, v in x.items() if k not in ("discriminator", "example", "nullable")}
    if x.get("nullable") and "type" in out:
        out["type"] = [out["type"], "null"]
    return out


def chat_yaml_path() -> Path:
    p = P3 / "api" / "chat.yaml"
    if not p.exists():
        pytest.skip("P3_설계/api/chat.yaml 없음(서비스 폴더 밖 실행)")
    return p


def stream_event_validator() -> Draft202012Validator:
    oas = yaml.safe_load(chat_yaml_path().read_text(encoding="utf-8"))
    defs = {k: _oas_to_js(v) for k, v in oas["components"]["schemas"].items()}
    return Draft202012Validator({"$ref": "#/$defs/StreamEvent", "$defs": defs})


def schema_errors(events: list[dict]) -> list[str]:
    v = stream_event_validator()
    out = []
    for i, e in enumerate(events):
        errs = list(v.iter_errors(e))
        if errs:
            out.append(f"#{i} {e.get('type')}: {min(errs, key=lambda er: len(list(er.path))).message[:120]}")
    return out


def agent_nodes(events: list[dict]) -> list[str]:
    return list(dict.fromkeys(e["node"] for e in events if e.get("type") == "agent"))


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)[:2000]
