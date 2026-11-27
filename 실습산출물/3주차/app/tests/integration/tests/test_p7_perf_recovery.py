"""성능·복구 측정 — TS-CM-25(TTFT) · TS-CM-26(재시작 복구). 실행 단계 W1-P7-01 → 마커 p7(기본 실행 제외).

실행: uv run pytest -m p7                 (TS-CM-25 만: -m "p7 and not disruptive")
TS-CM-25 는 IT_HW_PROFILE=gpu|cpu 가 필요하다(gpu: p95 ≤ 5초 판정, cpu: 측정값을 기준선으로 기록 — TBD-03).
TS-CM-26 은 disruptive 도 붙는다(파드 삭제·k3d 노드 컨테이너 재시작). Docker Desktop 재시작은 이 프로세스를 끊으므로
자동화하지 않고 별도 테스트를 skip 으로 남긴다(skip 은 PASS 아님 — 사람이 수행하고 기록).
"""
from __future__ import annotations

import math
import subprocess
import time
import uuid

import httpx
import pytest

from itlib.flows import Q_S1, Q_S3_OMNI, Q_S4_P1023, S4_OPTS, chat_stream
from itlib.k8s import APP_SERVICES

pytestmark = pytest.mark.p7

REPS = 5
QUESTIONS = [
    ("S1", Q_S1, {}),
    ("S2", "린넨 레귤러 셔츠에 적용되는 할인 있어?", {}),
    ("S3", Q_S3_OMNI, {}),
    ("S4", Q_S4_P1023, S4_OPTS),
]


def _rid(env, tag: str) -> str:
    return f"{tag}-{env.run_ts}-{uuid.uuid4().hex[:6]}"[:64]


def _p95(xs: list[float]) -> float:
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


# ---------------------------------------------------------------- TS-CM-25 TTFT
@pytest.fixture(scope="module")
def ttft_runs(env):
    if env.hw_profile not in ("gpu", "cpu"):
        pytest.fail("IT_HW_PROFILE=gpu|cpu 를 지정해야 한다(하드웨어 프로필 기록, TBD-03)", pytrace=False)
    rows = []
    with httpx.Client() as c:
        for rep in range(REPS + 1):  # rep 0 = 웜업(집계 제외)
            for sid, q, extra in QUESTIONS:
                opts = dict(extra)
                ut = opts.pop("user_type", "customer")
                res = chat_stream(c, env.api_gateway_url, q, _rid(env, f"ts-cm-25-{sid}-{rep}"), user_type=ut, **opts)
                rows.append({"rep": rep, "sid": sid, "first_token_s": res.first_t("token"),
                             "first_agent_s": res.first_t("agent"), "terminal": (res.terminal or {}).get("type")})
    return rows


def test_ts_cm_25_st01_ttft_p95(env, ttft_runs, record_property):
    measured = [r for r in ttft_runs if r["rep"] > 0]
    ttft = [r["first_token_s"] for r in measured if r["first_token_s"] is not None]
    record_property("hw_profile", env.hw_profile)
    record_property("rows", measured)
    assert len(ttft) == len(measured), ("첫 token 을 받지 못한 요청", [r for r in measured if r["first_token_s"] is None])
    p95 = _p95(ttft)
    record_property("ttft_p95_s", round(p95, 3))
    if env.hw_profile == "gpu":
        assert p95 <= 5.0, f"GPU 프로필 TTFT p95 {p95:.2f}s > 5s"


def test_ts_cm_25_st02_agent_event_before_first_token(ttft_runs):
    bad = [r for r in ttft_runs if r["rep"] > 0 and not (r["first_agent_s"] is not None and r["first_token_s"] is not None
                                                          and r["first_agent_s"] < r["first_token_s"])]
    assert bad == [], bad


# ---------------------------------------------------------------- TS-CM-26 재시작 복구
@pytest.fixture(scope="module")
def saved_conversation(env, kube):
    with kube.port_forward("app", "api-gateway", 8080) as gw, httpx.Client() as c:
        res = chat_stream(c, gw, Q_S3_OMNI, _rid(env, "ts-cm-26-pre"))
        conv = (res.done or {}).get("conversation_id")
        assert conv, res.summary()
        n = len(httpx.get(f"{gw}/api/chat/conversations/{conv}/messages", timeout=15).json())
    return {"conv": conv, "count": n}


@pytest.mark.disruptive
@pytest.mark.needs_kubectl
def test_ts_cm_26_st01_pod_delete_ready_within_120s(kube, saved_conversation, record_property):
    took = {}
    for app, (ns, _port) in APP_SERVICES.items():
        kube.run("delete", "pod", "-n", ns, "-l", f"app={app}", "--wait=false")
        time.sleep(2)
        took[app] = round(kube.wait_ready(ns, app, timeout=180), 1)
    record_property("ready_s", took)
    assert all(v <= 120 for v in took.values()), took


def _k3d_server(env, kube) -> str:
    name = env.k3d_cluster
    if not name:
        ctx = kube.run("config", "current-context").stdout.strip()
        name = ctx[len("k3d-"):] if ctx.startswith("k3d-") else ""
    if not name:
        pytest.fail("k3d 클러스터 이름을 알 수 없음 — IT_K3D_CLUSTER 지정", pytrace=False)
    return f"k3d-{name}-server-0"


@pytest.mark.disruptive
@pytest.mark.needs_kubectl
def test_ts_cm_26_st02_k3d_node_restart_all_ready_within_300s(env, kube, saved_conversation, record_property):
    node = _k3d_server(env, kube)
    p = subprocess.run(["docker", "restart", node], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[:300]
    t0 = time.monotonic()
    while True:  # API 서버가 다시 응답할 때까지
        ok, _ = kube.reachable()
        if ok:
            break
        if time.monotonic() - t0 > 300:
            pytest.fail("API 서버가 300s 안에 응답하지 않음", pytrace=False)
        time.sleep(3)
    for app, (ns, _port) in APP_SERVICES.items():
        kube.wait_ready(ns, app, timeout=max(1, 300 - (time.monotonic() - t0)))
    for app in ("postgres", "elasticsearch", "qdrant", "neo4j"):
        kube.wait_ready("data", app, timeout=max(1, 300 - (time.monotonic() - t0)))
    took = time.monotonic() - t0
    record_property("all_ready_s", round(took, 1))
    assert took <= 300, took


@pytest.mark.disruptive
def test_ts_cm_26_st02_docker_desktop_restart_manual():
    pytest.skip("Docker Desktop 재시작은 테스트 프로세스·port-forward 를 끊어 자동화하지 않는다 — 사람이 수행하고 "
                "W1-P7-01 검증 기록에 Ready 시간을 적는다(skip 은 PASS 아님)")


@pytest.mark.disruptive
@pytest.mark.needs_kubectl
def test_ts_cm_26_st03_history_and_new_question_after_restart(env, kube, saved_conversation, record_property):
    with kube.port_forward("app", "api-gateway", 8080) as gw, httpx.Client() as c:
        r = httpx.get(f"{gw}/api/chat/conversations/{saved_conversation['conv']}/messages", timeout=15)
        res = chat_stream(c, gw, Q_S1, _rid(env, "ts-cm-26-post"))
    record_property("messages", len(r.json()) if r.status_code == 200 else r.status_code)
    assert r.status_code == 200 and len(r.json()) == saved_conversation["count"], (r.status_code, saved_conversation)
    assert res.done is not None, res.summary()
