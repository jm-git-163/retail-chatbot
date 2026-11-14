"""FastAPI 계층 — SSE 직렬화(chat.yaml StreamEvent jsonschema)·순서·X-Request-Id·400 Problem·/healthz·구조화 로그·모델 연결 설정."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.config import Settings
from app.llm import openai_model_factory

from .conftest import event_rules, schema_errors
from .fakes import SETTINGS, FakeLLMs, Upstream, make_deps
from .scenarios import build


def parse_sse(text: str) -> list[dict]:
    frames = []
    for block in text.split("\n\n"):
        lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
        if not lines:
            continue
        f = dict(ln.split(": ", 1) for ln in lines)
        frames.append({"id": int(f["id"]), "event": f["event"], "data": json.loads(f["data"])})
    return frames


def client(sid: str, capsys=None):
    llms, up, req, _ = build(sid)
    app = create_app(make_deps(llms, up))
    return TestClient(app), req, llms, up


@pytest.mark.parametrize("sid", ["S1", "S2", "S3", "S4", "S1-limit", "OOS", "CLARIFY", "S3-noevidence"])
def test_sse_frames_match_chat_yaml(sid):
    c, req, _llms, _up = client(sid)
    with c:
        r = c.post("/agent/stream", json=req, headers={"X-Request-Id": f"rid-{sid}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-request-id"] == f"rid-{sid}"
    frames = parse_sse(r.text)
    events = [f["data"] for f in frames]
    assert [f["id"] for f in frames] == list(range(len(frames)))          # id: 0..n-1
    assert all(f["event"] == f["data"]["type"] for f in frames)            # SSE event 이름 = type
    assert schema_errors(events) == []
    assert event_rules(events) == []
    assert events[-1]["type"] == "done" and events[-1]["request_id"] == f"rid-{sid}"
    tok_idx = [i for i, e in enumerate(events) if e["type"] == "token"]
    cit_idx = [i for i, e in enumerate(events) if e["type"] == "citation"]
    if cit_idx and tok_idx:
        assert min(cit_idx) > max(tok_idx)
    assert {c_["id"] for c_ in events if c_["type"] == "citation"} == set(events[-1]["citations"])


def test_error_frame_is_last_and_schema_valid():
    llms, up, req, _ = build("S1")
    llms.router = ["not json"]
    with TestClient(create_app(make_deps(llms, up))) as c:
        r = c.post("/agent/stream", json=req)
    events = [f["data"] for f in parse_sse(r.text)]
    assert events[-1]["type"] == "error" and schema_errors(events) == [] and event_rules(events) == []
    assert events[-1]["request_id"] == r.headers["x-request-id"]


@pytest.mark.parametrize("body", [
    {"conversation_id": "c", "message": "", "user_type": "customer"},
    {"conversation_id": "c", "message": "hi", "user_type": "admin"},
    {"message": "hi", "user_type": "customer"},
    {"conversation_id": "c", "message": "hi", "user_type": "customer", "history": [{"role": "user", "content": "x"}] * 7},
])
def test_bad_request_is_400_problem(body):
    with TestClient(create_app(make_deps(FakeLLMs(), Upstream()))) as c:
        r = c.post("/agent/stream", json=body, headers={"X-Request-Id": "bad-1"})
    assert r.status_code == 400
    assert r.json()["code"] == "BAD_REQUEST" and r.json()["request_id"] == "bad-1" and r.json()["message"]


def test_malformed_json_is_400_problem():
    with TestClient(create_app(make_deps(FakeLLMs(), Upstream()))) as c:
        r = c.post("/agent/stream", content=b"{not json", headers={"Content-Type": "application/json", "X-Request-Id": "bad-2"})
    assert r.status_code == 400 and r.json()["code"] == "BAD_REQUEST" and r.json()["request_id"] == "bad-2"


def test_healthz_ok_degraded_and_503():
    with TestClient(create_app(make_deps(FakeLLMs(), Upstream()))) as c:
        assert c.get("/healthz").json()["status"] == "ok"
    with TestClient(create_app(make_deps(FakeLLMs(), Upstream(health={"/healthz": 503})))) as c:
        assert c.get("/healthz").json()["status"] == "degraded"
    with TestClient(create_app(make_deps(FakeLLMs(), Upstream(health={"/health/liveliness": 503})))) as c:
        r = c.get("/healthz")
        assert r.status_code == 503 and r.json()["code"]


def test_structured_json_logs_carry_request_id_and_no_secret(capsys):
    llms, up, req, _ = build("S1")
    with TestClient(create_app(make_deps(llms, up))) as c:
        c.post("/agent/stream", json=req, headers={"X-Request-Id": "rid-log-1"})
    lines = [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.startswith("{")]
    route = [ln for ln in lines if ln["msg"] == "route"]
    assert route and route[0]["requestId"] == "rid-log-1" and route[0]["intent"] == "S1" and route[0]["agent"] == "product_agent"
    assert all({"ts", "level", "service", "requestId", "msg"} <= set(ln) for ln in lines)
    calls = [ln for ln in lines if ln["msg"] == "model_call"]
    assert calls and all({"alias", "latency_ms", "tokens"} <= set(ln) for ln in calls)
    assert "sk-test-secret-value" not in json.dumps(lines, ensure_ascii=False)


def test_model_calls_carry_request_id_header_and_metadata():
    """실서비스 ModelFactory(ChatOpenAI) 설정 — 네트워크 없이 생성자 결과만 본다."""
    s = Settings(ai_gateway_url="http://ai-gateway.ai:4000", litellm_master_key="sk-secret-xyz")
    m = openai_model_factory(s)(role="gen", alias="chat-large", timeout=12.5, request_id="rid-77")
    assert m.model_name == "chat-large" and m.openai_api_base == "http://ai-gateway.ai:4000/v1"
    assert m.default_headers == {"X-Request-Id": "rid-77"}
    assert m.extra_body == {"metadata": {"request_id": "rid-77"}}
    assert m.max_retries == 0 and m.stream_usage is True and m.request_timeout == 12.5
    assert "sk-secret-xyz" not in repr(m) and "sk-secret-xyz" not in repr(s)


def test_model_factory_receives_request_id_and_aliases():
    llms, up, req, _ = build("S1")
    with TestClient(create_app(make_deps(llms, up))) as c:
        c.post("/agent/stream", json=req, headers={"X-Request-Id": "rid-m"})
    assert {m["request_id"] for m in llms.made} == {"rid-m"}
    roles = {(m["role"], m["alias"]) for m in llms.made}
    assert roles == {("router", "chat-small"), ("search", "chat-small"), ("gen", "chat-large")}
    router_t = next(m["timeout"] for m in llms.made if m["role"] == "router")
    gen_t = next(m["timeout"] for m in llms.made if m["role"] == "gen")
    assert router_t <= 8 and gen_t <= 60
    search_rids = {info["rid"] for _m, _p, info in up.calls}
    assert search_rids == {"rid-m"}                                       # 툴 HTTP 에도 X-Request-Id 전파


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_URL", "http://gw:4000/")
    monkeypatch.setenv("RETRIEVAL_URL", "http://r:8091")
    monkeypatch.setenv("CATALOG_URL", "http://c:8082")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "k")
    monkeypatch.setenv("CHAT_SMALL_ALIAS", "small-x")
    monkeypatch.setenv("CHAT_LARGE_ALIAS", "large-x")
    s = Settings.from_env()
    assert (s.ai_gateway_url, s.retrieval_url, s.catalog_url, s.chat_small_alias, s.chat_large_alias) == \
           ("http://gw:4000", "http://r:8091", "http://c:8082", "small-x", "large-x")
    assert s.litellm_master_key == "k" and "k'" not in repr(s)
    _ = SETTINGS, httpx
