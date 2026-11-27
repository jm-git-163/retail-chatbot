"""orchestrator ↔ AI Gateway(LiteLLM) — TS-CM-05 · TS-CM-08 (W1-P5-01 §3).

ai-gateway 는 port-forward(IT_AI_GATEWAY_URL :24000), 인증은 IT_LITELLM_MASTER_KEY(Bearer, 값은 기록하지 않는다).
"""
from __future__ import annotations

import json
import re
import time

import httpx
import pytest
from jsonschema import Draft202012Validator

from itlib.k8s import utc_now
from itlib.paths import AGENT_TOOLS_DIR

ALIASES = {"chat-small", "chat-large", "embed"}
# 클라우드 모델 흔적(LiteLLM 공급자 접두·호스트). 로컬 별칭 대상은 ollama/·ollama_chat/ 뿐이다(app/platform/litellm/config.yaml)
CLOUD_RX = re.compile(r"(?i)(api\.openai\.com|api\.anthropic\.com|generativelanguage\.googleapis|bedrock|azure|vertex_ai"
                      r"|\"model\"\s*:\s*\"(?:openai|anthropic|gemini|claude|gpt-)[^\"]*\")")


@pytest.fixture(scope="module")
def module_start():
    return utc_now()


def _chat(http, env, llm_headers, model: str, **extra) -> httpx.Response:
    body = {"model": model, "messages": [{"role": "user", "content": "한 단어로 답해: 안녕"}], "max_tokens": 16, **extra}
    return http.post(f"{env.ai_gateway_url}/v1/chat/completions", json=body, headers=llm_headers, timeout=60)


# ---------------------------------------------------------------- TS-CM-05 별칭 3종·클라우드 0
def test_ts_cm_05_st01_models_list_has_three_aliases(http, env, llm_headers, module_start, record_property):
    r = http.get(f"{env.ai_gateway_url}/v1/models", headers=llm_headers)
    assert r.status_code == 200, r.status_code
    ids = {m["id"] for m in r.json()["data"]}
    record_property("model_ids", sorted(ids))
    assert ALIASES <= ids, f"없는 별칭: {ALIASES - ids}"


def test_ts_cm_05_st02_chat_small_large_and_embed_1024(http, env, llm_headers, record_property):
    for alias in ("chat-small", "chat-large"):
        r = _chat(http, env, llm_headers, alias)
        assert r.status_code == 200, (alias, r.status_code, r.text[:200])
        record_property(f"{alias}.model", r.json().get("model"))
    r = http.post(f"{env.ai_gateway_url}/v1/embeddings", json={"model": "embed", "input": "린넨 셔츠"},
                  headers=llm_headers, timeout=60)
    assert r.status_code == 200, (r.status_code, r.text[:200])
    vec = r.json()["data"][0]["embedding"]
    record_property("embed.dim", len(vec))
    assert len(vec) == 1024


@pytest.mark.needs_kubectl
def test_ts_cm_05_st03_no_cloud_model_calls(http, env, llm_headers, kube, module_start, record_property):
    # ① 배포된 라우팅 대상이 모두 로컬(ollama)인지 — LiteLLM /model/info(관리 API, master key)
    #    확인 필요: /model/info 응답 필드(data[].litellm_params.model) — LiteLLM 프록시 문서 "Model Management"
    r = http.get(f"{env.ai_gateway_url}/model/info", headers=llm_headers)
    assert r.status_code == 200, r.status_code
    targets = sorted({(d.get("model_name"), d.get("litellm_params", {}).get("model")) for d in r.json().get("data", [])})
    record_property("deployments", targets)
    assert targets, "model/info 가 비어 있음"
    non_local = [t for t in targets if not str(t[1]).startswith(("ollama/", "ollama_chat/"))]
    assert non_local == [], f"로컬(ollama) 아닌 대상: {non_local}"
    # ② 이 모듈이 시작된 뒤의 ai-gateway 로그에 클라우드 공급자 흔적 0
    lines = kube.logs("ai", "ai-gateway", module_start)
    hits = [ln[:200] for ln in lines if CLOUD_RX.search(ln)]
    record_property("log_lines", len(lines))
    record_property("cloud_hits", len(hits))
    assert hits == [], hits[:5]


# ---------------------------------------------------------------- TS-CM-08 chat-small tool_calls
def _search_hybrid_tool() -> tuple[dict, dict]:
    spec = json.loads((AGENT_TOOLS_DIR / "search_hybrid.json").read_text(encoding="utf-8"))
    schema = dict(spec["input_schema"])
    params = {k: v for k, v in schema.items() if k != "$schema"}
    tool = {"type": "function", "function": {"name": spec["name"], "description": spec["description"], "parameters": params}}
    return tool, schema


TOOL_Q = "온라인에서 산 걸 매장에서 반품할 수 있어? 정책 문서를 검색해서 알려 줘."
CALLS = 10


@pytest.fixture(scope="module")
def tool_runs(env, llm_headers):
    tool, schema = _search_hybrid_tool()
    validator = Draft202012Validator(schema)
    body = {"model": "chat-small", "messages": [{"role": "user", "content": TOOL_Q}], "tools": [tool], "tool_choice": "auto"}
    runs = []
    with httpx.Client(timeout=httpx.Timeout(60, connect=5)) as c:
        # 웜업 1회(모델 적재 시간 제외, 집계에 넣지 않는다 — 단계 02 는 "호출 1회 지연" 기준)
        c.post(f"{env.ai_gateway_url}/v1/chat/completions", json=body, headers=llm_headers)
        for _ in range(CALLS):
            t0 = time.perf_counter()
            r = c.post(f"{env.ai_gateway_url}/v1/chat/completions", json=body, headers=llm_headers)
            dt = time.perf_counter() - t0
            rec = {"status": r.status_code, "latency_s": round(dt, 3), "tool_calls": 0, "valid": False, "args": None}
            if r.status_code == 200:
                calls = (r.json()["choices"][0]["message"].get("tool_calls") or [])
                rec["tool_calls"] = len(calls)
                if calls and calls[0]["function"]["name"] == "search_hybrid":
                    try:
                        args = json.loads(calls[0]["function"]["arguments"] or "{}")
                        rec["args"] = args
                        rec["valid"] = not list(validator.iter_errors(args))
                    except json.JSONDecodeError:
                        rec["args"] = calls[0]["function"]["arguments"][:200]
            runs.append(rec)
    return runs


def test_ts_cm_08_st01_tool_call_schema_accuracy_at_least_90(tool_runs, record_property):
    acc = sum(r["valid"] for r in tool_runs) / len(tool_runs)
    record_property("runs", tool_runs)
    record_property("accuracy", acc)
    assert all(r["status"] == 200 for r in tool_runs), [r["status"] for r in tool_runs]
    assert acc >= 0.9, f"툴 선택 정확도 {acc:.0%} < 90% (TBD-15)"


def test_ts_cm_08_st02_each_call_within_5s(tool_runs, record_property):
    lat = [r["latency_s"] for r in tool_runs]
    record_property("latency_s", lat)
    assert max(lat) <= 5.0, lat
