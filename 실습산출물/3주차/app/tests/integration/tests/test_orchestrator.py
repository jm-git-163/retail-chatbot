"""agent-orchestrator 실연결(ai-gateway·catalog·retrieval) — TS-S1-04 · TS-S2-04 · TS-S2-05 · TS-S3-02 · TS-S4-09 · TS-CM-09.

호출: POST {IT_ORCHESTRATOR_URL}/agent/stream (port-forward). 요청마다 X-Request-Id 를 지정해 로그를 대조한다.
시간 한도는 W1-P3-01 §4.2(P-4): 종단 90초 · router 8초 · S4 안마다 20초.
"""
from __future__ import annotations

import json
import re
import uuid
from functools import lru_cache

import httpx
import pytest

from itlib import contract, seed
from itlib.flows import (PROMO_ID_RX, Q_S1, S4_OPTS, Q_S4_P1023, agent_stream, mentions_promo, percents, sentences,
                         won_amounts)
from itlib.k8s import utc_now
from itlib.paths import GOLDEN_DEFAULT
from itlib.sse import check_order, record_stream

ROUTER_S = 8.0
DEADLINE_S = 90.0


def _rid(env, tag: str) -> str:
    return f"{tag}-{env.run_ts}-{uuid.uuid4().hex[:6]}"[:64]


@pytest.fixture(scope="module")
def client():
    with httpx.Client() as c:
        yield c


@pytest.fixture(scope="module")
def run(client, env):
    """같은 모듈 안에서 같은 질문은 한 번만 보낸다(단계 01·02 가 같은 스트림을 판정)."""
    cache: dict = {}

    def go(key: str, message: str, user_type: str = "customer", **extra):
        if key not in cache:
            rid = _rid(env, key)
            t0 = utc_now()
            res = agent_stream(client, env.orchestrator_url, message, rid, user_type=user_type, **extra)
            cache[key] = (res, rid, t0)
        return cache[key]
    return go


def _common(res) -> None:
    assert res.status == 200, (res.status, res.body)
    assert not res.timed_out, f"{res.total_s:.1f}s 안에 끝나지 않음"
    assert check_order(res.events) == [], check_order(res.events)
    assert contract.event_errors(res.events) == [], contract.event_errors(res.events)[:5]


def _next_worker(res) -> str | None:
    seen_router_end = False
    for e in res.events:
        if e.get("type") != "agent":
            continue
        if e.get("node") == "router" and e.get("status") == "end":
            seen_router_end = True
        elif seen_router_end and e.get("node") != "router":
            return e.get("node")
    return None


def _promo_cits(res) -> set[str]:
    return {seed.base_id(c["id"]) for c in res.citations("promotion")}


# ---------------------------------------------------------------- TS-S1-04 S1 실연결
def test_ts_s1_04_st01_router_s1_within_8s_then_product_agent(run, record_property):
    res, _, _ = run("ts-s1-04", Q_S1)
    record_stream(record_property, "s1", res)
    assert res.status == 200, (res.status, res.body)
    end = res.router_end()
    assert end is not None, "router end 이벤트 없음"
    assert end.get("intent") == "S1", end
    assert end["_t"] <= ROUTER_S, f"router end {end['_t']:.2f}s > {ROUTER_S}s"
    assert _next_worker(res) == "product_agent", _next_worker(res)


def test_ts_s1_04_st02_citations_within_query_result(run, record_property):
    res, _, _ = run("ts-s1-04", Q_S1)
    _common(res)
    assert res.total_s <= DEADLINE_S
    prods = res.citations("product")
    record_property("product_citations", [(c["id"], (c.get("card") or {}).get("price")) for c in prods])
    assert 1 <= len(prods) <= 5, len(prods)
    assert {c["id"] for c in prods} <= {"P-1003", "P-1021", "P-1023"}, {c["id"] for c in prods}
    assert all(c.get("card") and c["card"]["price"] <= 50000 for c in prods), prods
    done = res.done
    assert done is not None, res.terminal
    assert done["intent"] == "S1"
    assert set(done["citations"]) == {c["id"] for c in res.citations()}
    assert done["needs_check"] is False


# ---------------------------------------------------------------- TS-S2-04 카테고리 쿠폰
LIVING = {"PR-2026-11B", "PR-2026-11C"}
STACK_NEG = re.compile(r"중복\s*(?:적용\s*)?(?:이\s*)?(?:불가|안\s*돼|안\s*되|되지\s*않|할\s*수\s*없|없)")
STACK_POS = re.compile(r"중복\s*(?:적용\s*)?(?:이\s*)?(?:가능|돼|됩니다|할\s*수\s*있)")


def test_ts_s2_04_st01_router_s2_and_order(run, record_property):
    res, _, _ = run("ts-s2-04-a", "이번 주 리빙 카테고리 쿠폰 중복돼?")
    record_stream(record_property, "living", res)
    _common(res)
    end = res.router_end()
    assert end is not None and end.get("intent") == "S2", end


def test_ts_s2_04_st02_only_living_promotions_with_seed_values(run, record_property):
    res, _, _ = run("ts-s2-04-a", "이번 주 리빙 카테고리 쿠폰 중복돼?")
    text = res.text()
    cits = _promo_cits(res)
    record_property("promo_citations", sorted(cits))
    record_property("text", text[:500])
    assert cits and cits <= LIVING, cits
    others = (set(seed.promotions()) - LIVING)
    assert not (others & set(PROMO_ID_RX.findall(text))), PROMO_ID_RX.findall(text)
    assert not any(seed.promotions()[o]["name"] in text for o in others), "다른 프로모션 이름 언급"
    # 할인 수치 = 시드 값(11B 20,000원 · 11C 10%)
    allowed_won = {seed.promotions()[p]["discount_value"] for p in cits if seed.promotions()[p]["discount_type"] == "amount"}
    allowed_pct = {seed.promotions()[p]["discount_value"] for p in cits if seed.promotions()[p]["discount_type"] == "percent"}
    assert won_amounts(text) <= allowed_won, (won_amounts(text), allowed_won)
    assert percents(text) <= allowed_pct, (percents(text), allowed_pct)
    # 중복 가능 여부 = 시드 stackable
    for p in cits:
        rx = STACK_POS if seed.promotions()[p]["stackable"] else STACK_NEG
        assert rx.search(text), (p, "stackable", seed.promotions()[p]["stackable"], text[:300])


def test_ts_s2_04_st03_no_applicable_promotion_mentions_ended(run, record_property):
    res, _, _ = run("ts-s2-04-b", "베이직 옥스포드 셔츠(P-1001) 할인 있어?")
    record_stream(record_property, "p1001", res)
    _common(res)
    text = res.text()
    record_property("text", text[:500])
    assert "적용 가능한 프로모션이 없" in text, text[:300]
    pr07 = seed.promotions()["PR-2026-07"]
    if mentions_promo(text, "PR-2026-07", pr07["name"]):
        for s in sentences(text):
            if mentions_promo(s, "PR-2026-07", pr07["name"]):
                assert "종료" in s, ("PR-2026-07 은 '종료'로만 언급해야 함", s)
    assert _promo_cits(res) <= {"PR-2026-07"}, _promo_cits(res)
    assert res.done is not None and res.done["needs_check"] is False, res.terminal


# ---------------------------------------------------------------- TS-S2-05 온라인·매장 차이
def test_ts_s2_05_st01_intent_s2(run, record_property):
    res, _, _ = run("ts-s2-05", "온라인이랑 매장 할인 달라?")
    record_stream(record_property, "channel", res)
    _common(res)
    assert res.done is not None and res.done["intent"] == "S2", res.terminal


def test_ts_s2_05_st02_channel_split(run, record_property):
    res, _, _ = run("ts-s2-05", "온라인이랑 매장 할인 달라?")
    text = res.text()
    record_property("text", text[:600])
    assert "온라인" in text and "매장" in text, text[:300]
    promos = seed.promotions()
    for s in sentences(text):
        if "매장" in s and "온라인" not in s:
            bad = [p for p in ("PR-2026-11A", "PR-2026-11D") if mentions_promo(s, p, promos[p]["name"])]
            assert not bad, ("매장 쪽 문장에 온라인 전용 프로모션", bad, s)
        if "온라인" in s and "매장" not in s:
            assert not mentions_promo(s, "PR-2026-11C", promos["PR-2026-11C"]["name"]), ("온라인 쪽 문장에 매장 전용", s)
    assert _promo_cits(res) <= set(promos), _promo_cits(res)


# ---------------------------------------------------------------- TS-S3-02 근거 없는 정책 질문
Q_DUTY = "해외 직구 관세는 누가 내?"


@pytest.mark.needs_kubectl
def test_ts_s3_02_st01_router_s3_and_search_calls(run, http, env, kube, record_property):
    # 전제: 실행 전 /search/hybrid 에서 bm25_rank·vector_rank ≤ 3 동시 충족 hit 0
    pre = http.post(f"{env.retrieval_url}/search/hybrid", json={"query": Q_DUTY, "top_k": 10, "filters": {"doc_type": "policy"}})
    assert pre.status_code == 200, pre.text
    strong = [h["doc_id"] for h in pre.json()["hits"]
              if (h.get("bm25_rank") or 99) <= 3 and (h.get("vector_rank") or 99) <= 3]
    record_property("precondition_strong_hits", strong)
    assert strong == [], f"전제 불충족: 관련도 기준 충족 hit {strong}"
    res, rid, t0 = run("ts-s3-02", Q_DUTY)
    record_stream(record_property, "duty", res)
    end = res.router_end()
    assert end is not None and end.get("intent") == "S3", end
    calls = [ln for ln in kube.json_logs("app", "retrieval-service", t0)
             if ln.get("requestId") == rid and ln.get("msg") == "request" and ln.get("path") == "/search/hybrid"]
    record_property("search_hybrid_calls", len(calls))
    # policy 1회 + faq 대체 1회 이하 → 1~2회(retrieval 로그에는 filters 가 없어 종류는 구분하지 못함)
    assert 1 <= len(calls) <= 2, len(calls)


def test_ts_s3_02_st02_cannot_confirm_and_handoff(run, record_property):
    res, _, _ = run("ts-s3-02", Q_DUTY)
    _common(res)
    text = res.text()
    record_property("text", text[:400])
    assert "확인할 수 없" in text and "상담원" in text, text[:300]
    nums = re.findall(r"\d[\d,]*\s*(?:원|일|%|시간|개월|주|년)", text)
    assert nums == [], f"금액·기간 숫자 {nums}"
    assert res.citations() == []
    assert res.done is not None, res.terminal
    assert res.done["needs_check"] is True
    assert res.done["citations"] == []


# ---------------------------------------------------------------- TS-S4-09 S4 사실 고정
NEGATION_RX = re.compile(r"(종료|끝난|없|않|아니)")

@pytest.mark.needs_kubectl
def test_ts_s4_09_st01_router_s4_and_time_limits(run, kube, record_property):
    res, rid, t0 = run("ts-s4-09", Q_S4_P1023, **S4_OPTS)
    record_stream(record_property, "s4", res)
    assert res.status == 200, (res.status, res.body)
    end = res.router_end()
    assert end is not None and end.get("intent") == "S4", end
    assert res.total_s <= DEADLINE_S, res.total_s
    gens = [ln for ln in kube.json_logs("app", "agent-orchestrator", t0)
            if ln.get("requestId") == rid and ln.get("msg") == "model_call" and ln.get("role") == "gen"]
    record_property("gen_latency_ms", [g.get("latency_ms") for g in gens])
    assert gens, "생성 호출 로그(model_call role=gen) 없음"
    assert all((g.get("latency_ms") or 0) <= 20000 for g in gens), [g.get("latency_ms") for g in gens]


def test_ts_s4_09_st02_facts_fixed_to_catalog(run, record_property):
    res, _, _ = run("ts-s4-09", Q_S4_P1023, **S4_OPTS)
    _common(res)
    done = res.done
    assert done is not None, res.terminal
    variants = done.get("variants") or []
    record_property("variants", variants)
    assert len(variants) == 3, variants
    assert all(v["status"] in ("ok", "regenerated", "excluded") for v in variants)
    price = seed.products()["P-1023"]["price"]
    for v in variants:
        if v["status"] == "excluded":
            continue
        t = res.text(v["variant"])
        record_property(f"variant{v['variant']}", t[:300])
        for sent in sentences(t):  # "20%" 를 진행 중 할인으로 쓴 문장(부정·종료 표현 없이 20% 언급) 0
            if "20%" in sent.replace(" ", ""):
                assert NEGATION_RX.search(sent), ("통과한 안에 20% 를 진행 중 할인으로 쓴 문장", v["variant"], sent)
        assert won_amounts(t) <= {price}, (v["variant"], won_amounts(t))
    cits = res.citations()
    assert "P-1023" in {c["id"] for c in cits}, [c["id"] for c in cits]
    assert {c["kind"] for c in cits} <= {"product", "promotion", "brand_guide"}, {c["kind"] for c in cits}


# ---------------------------------------------------------------- TS-CM-09 골든 질문
@lru_cache(maxsize=None)
def _golden(path: str) -> list[dict]:
    from pathlib import Path

    p = Path(path) if path else GOLDEN_DEFAULT
    if not p.is_file():
        pytest.fail(f"골든 질문 세트 없음: {p} — W1-P4-04 작성 예정(시나리오 §6 G-8). IT_GOLDEN_SET 로 경로 지정. "
                    "형식: [{id, message, user_type, expected_intent, factual(bool), expected_citations?}]", pytrace=False)
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def golden_runs(client, env):
    out = []
    for q in _golden(env.golden_set):
        rid = _rid(env, f"ts-cm-09-{q.get('id', 'q')}")
        res = agent_stream(client, env.orchestrator_url, q["message"], rid, user_type=q.get("user_type", "customer"),
                           **{k: q[k] for k in ("channel", "tone", "length") if k in q})
        out.append((q, res))
    return out


def test_ts_cm_09_st01_router_accuracy_at_least_80(golden_runs, record_property):
    ok = [(q.get("id"), (r.router_end() or {}).get("intent"), q["expected_intent"]) for q, r in golden_runs]
    acc = sum(got == exp for _, got, exp in ok) / len(ok)
    record_property("results", ok)
    record_property("accuracy", acc)
    assert acc >= 0.8, f"분류 정확도 {acc:.0%} < 80%"


def test_ts_cm_09_st02_citation_rate_and_existence(golden_runs, record_property):
    facts = [(q, r) for q, r in golden_runs if q.get("factual")]
    assert facts, "골든 세트에 사실 답변(factual) 질문이 없음"
    with_cit = [(q, r) for q, r in facts if r.done and r.done.get("citations")]
    rate = len(with_cit) / len(facts)
    unknown = sorted({c for _, r in facts if r.done for c in r.done.get("citations", [])
                      if seed.base_id(c) not in seed.all_ids()})
    record_property("citation_rate", rate)
    record_property("unknown_citation_ids", unknown)
    assert rate >= 0.8, f"근거 표시율 {rate:.0%} < 80%"
    assert unknown == [], unknown


S4_EXTRA = {k: v for k, v in S4_OPTS.items() if k != "user_type"}
CLASSIFY_SET = [
    ("s1", Q_S1, "customer", {}),
    ("s2", "린넨 레귤러 셔츠에 적용되는 할인 있어?", "customer", {}),
    ("s3", "온라인에서 산 걸 매장에서 반품할 수 있어?", "customer", {}),
    ("s4", Q_S4_P1023, "marketer", S4_EXTRA),
    ("oos", "내 주문 취소해 줘", "customer", {}),
]


@pytest.mark.needs_kubectl
def test_ts_cm_09_st03_route_log_per_request_id(client, env, kube, record_property):
    t0 = utc_now()
    sent = []
    for tag, msg, ut, extra in CLASSIFY_SET:
        rid = _rid(env, f"ts-cm-09-{tag}")
        res = agent_stream(client, env.orchestrator_url, msg, rid, user_type=ut, **extra)
        sent.append((rid, (res.router_end() or {}).get("intent")))
    logs = kube.json_logs("app", "agent-orchestrator", t0)
    rows = []
    for rid, ev_intent in sent:
        lines = [ln for ln in logs if ln.get("requestId") == rid and ln.get("msg") == "route"]
        rows.append({"rid": rid, "event_intent": ev_intent, "log_lines": len(lines),
                     "log": [(ln.get("intent"), ln.get("agent")) for ln in lines]})
    record_property("rows", rows)
    for row in rows:
        assert row["event_intent"] is not None, ("router end 이벤트 없음", row)
        assert row["log_lines"] >= 1, ("요청 ID 의 route 로그 없음", row)
        intent, agent = row["log"][0]
        assert intent and agent, ("route 로그에 intent·담당 노드 없음", row)
        assert intent == row["event_intent"], ("로그 intent ≠ agent{router,end}.intent", row)
