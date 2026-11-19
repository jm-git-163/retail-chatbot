"""오류 경로(장애 주입) — TS-S3-04 · TS-CM-06 · TS-CM-07 · TS-CM-13. 마커 disruptive(기본 실행 제외).

실행: uv run pytest -m disruptive  (test-all.ps1 은 비파괴 통합 뒤 2단계로 실행, -SkipDisruptive 로 끈다)
장애 주입 수단(모두 되돌릴 수 있고 finally 에서 원복 + Ready 대기, 데이터 삭제 없음):
  - kubectl scale --replicas=0 (Deployment ai-gateway, StatefulSet elasticsearch·qdrant·neo4j·postgres — PVC 유지)
  - ConfigMap litellm-config 의 chat-large 대상 모델을 Ollama 에 없는 이름으로 바꾼 뒤 rollout restart(원문으로 되돌림)
  - agent-orchestrator 의 AI_GATEWAY_URL 을 지연 스텁(이 테스트가 만든 파드·서비스 it-slow-llm)으로 바꿈(원래 값으로 되돌림)
대상 파드가 재시작되면 test-all.ps1 의 port-forward 가 끊기므로 이 모듈은 요청마다 임시 port-forward 를 연다.
"""
from __future__ import annotations

import json
import time
import uuid

import httpx
import pytest
import yaml

from itlib import contract
from itlib.flows import HANGUL_RX, Q_S1, Q_S3_OMNI, agent_stream, chat_stream
from itlib.k8s import utc_now
from itlib.sse import check_order, record_stream

pytestmark = [pytest.mark.disruptive, pytest.mark.needs_kubectl]

AI_GW = [("deploy", "ai-gateway", "ai", "ai-gateway")]
ES_QDRANT = [("statefulset", "elasticsearch", "data", "elasticsearch"), ("statefulset", "qdrant", "data", "qdrant")]
NEO4J = [("statefulset", "neo4j", "data", "neo4j")]
POSTGRES = [("statefulset", "postgres", "data", "postgres")]
HYBRID_BODY = {"query": Q_S3_OMNI, "top_k": 5, "filters": {"doc_type": "policy"}}


def _rid(env, tag: str) -> str:
    return f"{tag}-{env.run_ts}-{uuid.uuid4().hex[:6]}"[:64]


def _problem_ok(body) -> list[str]:
    errs = contract.errors("retrieval", "Problem", body) if isinstance(body, dict) else ["본문이 JSON 객체 아님"]
    if isinstance(body, dict) and not body.get("request_id"):
        errs.append("request_id 없음")
    return errs


# ================================================================ ai-gateway 0 레플리카
@pytest.fixture(scope="class")
def ai_gateway_down(kube):
    with kube.scaled_to_zero(AI_GW):
        yield {"since": utc_now()}


class TestWhileAiGatewayDown:
    """ai-gateway 를 0 으로 줄인 동안. TS-CM-07 단계 01 을 먼저 보낸다 — agent-orchestrator readiness 가 ai-gateway 연결을
    보므로(503) 약 30초 뒤 orchestrator 가 Service 엔드포인트에서 빠질 수 있다(실제 상태를 property 로 기록)."""

    def test_ts_cm_07_st01_llm_unavailable_error_event(self, kube, env, ai_gateway_down, record_property):
        record_property("orchestrator_ready_at_request", kube.ready_status("app", "agent-orchestrator"))
        rid = _rid(env, "ts-cm-07-a")
        ai_gateway_down["cm07_rid"] = rid
        with kube.port_forward("app", "api-gateway", 8080) as gw, httpx.Client() as c:
            res = chat_stream(c, gw, Q_S1, rid, deadline_s=30)
        record_stream(record_property, "cm07a", res)
        assert res.status == 200, (res.status, res.body)
        assert check_order(res.events) == [], check_order(res.events)
        err = res.terminal
        assert err is not None and err["type"] == "error", res.summary()
        assert err.get("code") == "LLM_UNAVAILABLE", err
        assert err.get("retryable") is True and err.get("request_id"), err
        assert res.done is None and res.of("token") == [], "error 전에 token/done 이 있으면 안 됨"
        msg = err.get("message", "")
        record_property("error_message", msg[:200])
        assert msg.strip() and HANGUL_RX.search(msg), ("사용자용 한국어 문장이어야 함", msg)
        assert "다시 시도" in msg, ("'다시 시도' 안내 없음(AC-FR13-3)", msg)
        for bad in ("http://", ".svc", "Exception"):
            assert bad not in msg, (bad, msg)

    def test_ts_cm_07_st03_history_after_error(self, kube, env, pg, ai_gateway_down, record_property):
        rid = ai_gateway_down.get("cm07_rid")
        assert rid, "단계 01 이 먼저 실행되어야 함"
        with pg.cursor() as cur:
            cur.execute("SELECT DISTINCT conversation_id::text FROM chat.message WHERE request_id = %s", (rid,))
            convs = [c for (c,) in cur.fetchall()]
        assert len(convs) == 1, ("요청 ID 로 저장된 대화가 1개여야 함", convs)
        with kube.port_forward("app", "api-gateway", 8080) as gw:
            r = httpx.get(f"{gw}/api/chat/conversations/{convs[0]}/messages", timeout=15)
        assert r.status_code == 200, r.text
        msgs = r.json()
        record_property("messages", [(m["role"], m["content"][:40]) for m in msgs])
        users = [m for m in msgs if m["role"] == "user"]
        assistants = [m for m in msgs if m["role"] == "assistant"]
        record_property("assistant_count", len(assistants))  # 오류 상태로 남거나 없음 — 실제 처리 값 기록
        assert len(users) == 1 and users[0]["content"] == Q_S1, users
        assert len(assistants) <= 1, assistants

    def test_ts_s3_04_st01_embed_down_degraded_bm25_only(self, kube, ai_gateway_down, record_property):
        with kube.port_forward("app", "retrieval-service", 8091) as url:
            t0 = time.perf_counter()
            r = httpx.post(f"{url}/search/hybrid", json=HYBRID_BODY, timeout=30)
            dt = time.perf_counter() - t0
        record_property("elapsed_s", round(dt, 3))
        assert r.status_code == 200, r.text
        body = r.json()
        record_property("hits", [(h["doc_id"], h.get("bm25_rank"), h.get("vector_rank")) for h in body["hits"]])
        assert body["degraded"] is True
        assert len(body["hits"]) >= 1
        assert all(h.get("vector_rank") is None for h in body["hits"])
        assert dt <= 5.0, f"{dt:.2f}s > 5s(툴 1회 한도)"

    def test_ts_s3_04_st02_healthz_recorded(self, kube, ai_gateway_down, record_property):
        with kube.port_forward("app", "retrieval-service", 8091) as url:
            r = httpx.get(f"{url}/healthz", timeout=15)
        record_property("healthz_status", r.status_code)
        record_property("healthz_body", r.text[:300])
        # 계약상 200(status=degraded) 또는 503 둘 다 허용 — 실제 값 기록(판정은 단계 01 기준)
        assert r.status_code in (200, 503), r.status_code
        if r.status_code == 200:
            assert r.json().get("status") in ("ok", "degraded"), r.text


# ================================================================ TS-CM-07 ② router 지연 > 8초
@pytest.fixture(scope="class")
def slow_router(kube, env):
    with kube.slow_http_stub("it-slow-llm", "app", env.stub_image, 4000, delay_s=30) as stub_url:
        with kube.env_override("agent-orchestrator", "app", "AI_GATEWAY_URL", stub_url, "agent-orchestrator"):
            yield stub_url


class TestRouterDelay:
    def test_ts_cm_07_st02_router_timeout_error_within_9s(self, kube, env, slow_router, record_property):
        rid = _rid(env, "ts-cm-07-b")
        with kube.port_forward("app", "api-gateway", 8080) as gw, httpx.Client() as c:
            res = chat_stream(c, gw, Q_S1, rid, deadline_s=30)
        record_stream(record_property, "cm07b", res)
        assert res.status == 200, (res.status, res.body)
        err = res.terminal
        assert err is not None and err["type"] == "error", res.summary()
        assert err.get("code") == "LLM_UNAVAILABLE" and err.get("retryable") is True, err
        assert err["_t"] <= 9.0, f"error 도착 {err['_t']:.2f}s > 8+1s"
        assert res.total_s < 10.0, res.total_s


# ================================================================ TS-CM-06 chat-large → chat-small 폴백
def _break_chat_large(text: str) -> str:
    cfg = yaml.safe_load(text)
    for m in cfg["model_list"]:
        if m["model_name"] == "chat-large":
            m["litellm_params"]["model"] = "ollama_chat/it-missing-model-w1p502:0"
    cfg.setdefault("litellm_settings", {})["num_retries"] = 0
    return yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)


@pytest.fixture(scope="class")
def broken_chat_large(kube):
    with kube.configmap_override("litellm-config", "ai", "config.yaml", _break_chat_large, "ai-gateway", "ai-gateway"):
        yield utc_now()


class TestChatLargeFallback:
    def test_ts_cm_06_st01_st02_fallback_stream_completes(self, kube, env, llm_headers, broken_chat_large, record_property):
        body = {"model": "chat-large", "stream": True, "max_tokens": 32,
                "messages": [{"role": "user", "content": "한 문장으로 인사해 줘"}]}
        models, done, chunks = set(), False, 0
        with kube.port_forward("ai", "ai-gateway", 4000) as url:
            t0 = time.perf_counter()
            with httpx.stream("POST", f"{url}/v1/chat/completions", json=body, headers=llm_headers,
                              timeout=httpx.Timeout(70, connect=5)) as r:
                status = r.status_code
                if status == 200:
                    for line in r.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        chunks += 1
                        if obj.get("model"):
                            models.add(obj["model"])
            dt = time.perf_counter() - t0
        record_property("status", status)
        record_property("elapsed_s", round(dt, 2))
        record_property("response_model_values", sorted(models))  # TBD-12 증거: 별칭/실제 모델명 형태
        assert status == 200, status
        assert done and chunks > 0, ("스트림이 [DONE] 으로 끝나지 않음", chunks)
        assert dt <= 60.0, dt
        # 단계 02: 폴백 로그
        lines = kube.logs("ai", "ai-gateway", broken_chat_large)
        fb = [ln[:200] for ln in lines if "fallback" in ln.lower()]
        record_property("fallback_log_lines", len(fb))
        record_property("fallback_log_sample", fb[:3])
        assert len(fb) >= 1, "LiteLLM 폴백 로그 없음"


# ================================================================ TS-CM-13 저장소 다운
@pytest.fixture(scope="class")
def es_qdrant_down(kube):
    with kube.scaled_to_zero(ES_QDRANT):
        yield utc_now()


class TestSearchStoresDown:
    def test_ts_cm_13_st01_hybrid_503_problem_and_healthz_503(self, kube, es_qdrant_down, record_property):
        with kube.port_forward("app", "retrieval-service", 8091) as url:
            r = httpx.post(f"{url}/search/hybrid", json=HYBRID_BODY, headers={"X-Request-Id": "ts-cm-13-01"}, timeout=30)
            h = httpx.get(f"{url}/healthz", timeout=15)
        record_property("hybrid", (r.status_code, r.text[:200]))
        record_property("healthz", (h.status_code, h.text[:300]))
        assert r.status_code == 503, r.text
        assert _problem_ok(r.json()) == [], r.text
        assert h.status_code == 503, ("healthz 가 503 이 아님", h.status_code, h.text[:200])

    def test_ts_cm_13_st03_agent_says_cannot_confirm(self, kube, env, es_qdrant_down, record_property):
        rid = _rid(env, "ts-cm-13-c")
        with kube.port_forward("app", "agent-orchestrator", 8090) as url, httpx.Client() as c:
            res = agent_stream(c, url, Q_S3_OMNI, rid)
        record_stream(record_property, "cm13c", res)
        assert res.status == 200, (res.status, res.body)
        assert res.error is None, ("error 이벤트가 아니라 확인 불가 답변이어야 함", res.error)
        text = res.text()
        record_property("text", text[:300])
        assert "확인할 수 없" in text and "상담원" in text, text[:300]
        assert res.done is not None and res.done["needs_check"] is True and res.done["citations"] == [], res.done
        logs = kube.json_logs("app", "agent-orchestrator", es_qdrant_down)
        tool_err = [ln for ln in logs if ln.get("requestId") == rid and ln.get("msg") == "tool_error"]
        calls = [ln for ln in kube.json_logs("app", "retrieval-service", es_qdrant_down)
                 if ln.get("requestId") == rid and ln.get("path") == "/search/hybrid" and ln.get("msg") == "request"]
        record_property("tool_errors", [(t.get("tool"), t.get("code"), t.get("retries")) for t in tool_err])
        record_property("retrieval_hybrid_calls", len(calls))
        assert any(t.get("code") == "UPSTREAM_ERROR" for t in tool_err), "툴 결과 UPSTREAM_ERROR 로그 없음"
        assert len(calls) >= 2, ("같은 입력 재시도 1회(호출 ≥ 2) 기대", len(calls))


@pytest.fixture(scope="class")
def neo4j_down(kube):
    with kube.scaled_to_zero(NEO4J):
        yield utc_now()


class TestGraphStoreDown:
    def test_ts_cm_13_st02_graph_503_problem(self, kube, neo4j_down, record_property):
        with kube.port_forward("app", "retrieval-service", 8091) as url:
            r = httpx.post(f"{url}/search/graph", json={"query": "린넨 레귤러 셔츠에 적용되는 프로모션"},
                           headers={"X-Request-Id": "ts-cm-13-02"}, timeout=30)
        record_property("graph", (r.status_code, r.text[:200]))
        assert r.status_code == 503, r.text
        assert _problem_ok(r.json()) == [], r.text


@pytest.fixture(scope="class")
def postgres_down(kube):
    with kube.scaled_to_zero(POSTGRES):
        yield utc_now()
    # 원복 뒤 DB 를 쓰는 서비스가 다시 Ready 인지(readiness 에 db 포함)
    kube.wait_ready("app", "catalog-service", timeout=300)
    kube.wait_ready("app", "chat-service", timeout=300)


class TestCatalogDbDown:
    def test_ts_cm_13_st04_catalog_5xx_problem(self, kube, postgres_down, record_property):
        with kube.port_forward("app", "catalog-service", 8082) as url:
            r = httpx.get(f"{url}/api/catalog/products", timeout=90)
        record_property("status", r.status_code)  # catalog.yaml 에 5xx 정의 없음(G-5) — 실제 코드 기록
        record_property("body", r.text[:200])
        assert 500 <= r.status_code <= 599, r.status_code
        body = r.json()
        assert contract.errors("catalog", "Problem", body) == [], body
