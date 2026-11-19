"""설계 시나리오 14개 — graph_spec scenarios[].path·expect 를 실제 그래프(가짜 LLM·가짜 HTTP)에서 확인한다."""
from __future__ import annotations

import pytest

from app import spec

from .conftest import agent_nodes, dumps, event_rules, expect_errors, run_graph, scenario, schema_errors
from .scenarios import build

SIDS = [s["id"] for s in spec.graph_spec()["scenarios"]]
EXPECTED_AGENT_NODES = {
    "S1": ["router", "product_agent", "critic", "responder"],
    "S2": ["router", "promo_agent", "critic", "responder"],
    "S3": ["router", "faq_agent", "critic", "responder"],
    "S4": ["router", "copywriter_agent", "critic", "responder"],
    "OOS": ["router", "responder"],
    "CLARIFY": ["router", "responder"],
}


def run_sid(sid: str, patch_spec=None) -> dict:
    llms, up, req, patch = build(sid)
    for path, v in patch.items():
        patch_spec(list(path), v)
    r = run_graph(llms, up, req)
    r["llms"], r["up"] = llms, up
    return r


def test_all_design_scenarios_have_a_test():
    assert len(SIDS) == 14 and {"S1", "S2", "S3", "S4"} <= set(SIDS)


@pytest.mark.parametrize("sid", SIDS)
def test_scenario(sid, patch_spec):
    sc = scenario(sid)
    r = run_sid(sid, patch_spec)
    assert not r["error"], f"{sid} 예외 {r['error']!r}"
    assert r["path"] == sc["path"], f"{sid} 경로 {r['path']}"
    assert expect_errors(sid, sc["expect"], r) == [], dumps(r["events"])
    assert event_rules(r["events"]) == []
    assert schema_errors(r["events"]) == [], schema_errors(r["events"])
    done = r["events"][-1]
    assert done["type"] == "done" and done["request_id"] == "req-test"
    # 노드 writes ⊆ graph_spec nodes[].writes
    for node, keys in r["updates"]:
        assert keys <= set(spec.node(node)["writes"]), f"{node} 가 writes 밖 키 {keys - set(spec.node(node)['writes'])}"
    # 모든 답변: 인용이 있거나, 없으면 확인 필요 — 예외는 부재 안내(S1-empty)·범위 밖·되묻기(설계서 §6.4·§7.2)
    if done["intent"] in ("S1", "S2", "S3", "S4") and sid not in ("S1-empty", "CLARIFY"):
        assert done["citations"] or done["needs_check"], sid


@pytest.mark.parametrize("key,sid", [("S1", "S1"), ("S2", "S2"), ("S3", "S3"), ("S4", "S4"), ("OOS", "OOS"), ("CLARIFY", "CLARIFY")])
def test_routing_agent_events_and_done_intent(key, sid, patch_spec):
    r = run_sid(sid, patch_spec)
    assert agent_nodes(r["events"]) == EXPECTED_AGENT_NODES[key]
    router_end = next(e for e in r["events"] if e.get("type") == "agent" and e["node"] == "router" and e["status"] == "end")
    assert router_end["intent"] == r["events"][-1]["intent"] == scenario(sid)["expect"]["intent"]


def test_s1_partial_reuses_retrieved_without_tool_calls(patch_spec):
    r = run_sid("S1-partial", patch_spec)
    catalog_calls = r["up"].count("/api/catalog")
    assert catalog_calls == 2                       # 검색 단계 1회분(get_categories·get_products)만
    retry = next(e for e in r["events"] if e.get("type") == "agent" and e["status"] == "retry")
    assert retry["node"] == "critic"
    tokens = [e["text"] for e in r["events"] if e["type"] == "token"]
    assert tokens[0].startswith("린넨 레귤러 셔츠는 45,000원") and "32,000원" in tokens[1]
    assert not any("P-9999" in t for t in tokens)   # C-1 보류 문장은 나가지 않는다


def test_s1_limit_keeps_passed_citation_and_says_check(patch_spec):
    r = run_sid("S1-limit", patch_spec)
    tokens = [e["text"] for e in r["events"] if e["type"] == "token"]
    assert not any("39,000" in t for t in tokens)
    assert "확인이 필요" in tokens[-1]
    assert r["events"][-1]["citations"] == ["P-1023"]
    assert len(r["llms"].gen) == 1                  # 4번째 생성 대본은 쓰이지 않음(상한 2회)


def test_s1_empty_absence_without_generation(patch_spec):
    r = run_sid("S1-empty", patch_spec)
    tokens = [e["text"] for e in r["events"] if e["type"] == "token"]
    assert tokens == ["조건에 맞는 상품이 없어요. 가격 상한을 60,000원으로 올려 볼까요?"]
    assert not any(s["role"] == "gen" for s in r["llms"].seen)


def test_s1_searchfail_is_real_graph_recursion_error(patch_spec):
    r = run_sid("S1-searchfail", patch_spec)
    t = next(t for t in r["trace"] if t["node"] == "product_agent")
    assert t["outcome"] == "recursion_error" and t["held"] == ["C-5"]
    assert not any(s["role"] == "gen" for s in r["llms"].seen)


def test_s2_ended_promotion_cited_with_graph_path(patch_spec):
    r = run_sid("S2", patch_spec)
    cits = [e for e in r["events"] if e["type"] == "citation"]
    graph = [c for c in cits if c["kind"] == "graph"]
    assert graph and all(c["path"] for c in graph)
    assert {"PR-2026-11D", "PR-2026-07"} <= {c["id"] for c in cits}


def test_s3_noevidence_does_not_call_generation(patch_spec):
    r = run_sid("S3-noevidence", patch_spec)
    assert not any(s["role"] == "gen" for s in r["llms"].seen)
    assert "확인할 수 없습니다" in [e for e in r["events"] if e["type"] == "token"][-1]["text"]


def test_s4_variant_tokens_and_exclusion(patch_spec):
    r = run_sid("S4", patch_spec)
    toks = [e for e in r["events"] if e["type"] == "token"]
    assert [t["variant"] for t in toks] == [1, 2]
    assert not any("20%" in t["text"] or "39,000" in t["text"] for t in toks)
    v3 = r["events"][-1]["variants"][2]
    assert v3["reason"].startswith("수치 불일치")


def test_s4_budget_excludes_without_calling_model(patch_spec):
    r = run_sid("S4-budget", patch_spec)
    assert sum(1 for s in r["llms"].seen if s["role"] == "gen") == 2
    assert any("시간 예산 초과" in w for w in r["events"][-1]["warnings"])


def test_oos_does_not_call_router_model(patch_spec):
    r = run_sid("OOS", patch_spec)
    assert not r["llms"].seen
    assert "마이페이지" in [e for e in r["events"] if e["type"] == "token"][0]["text"]


def test_clarify_lists_candidates(patch_spec):
    r = run_sid("CLARIFY", patch_spec)
    text = [e for e in r["events"] if e["type"] == "token"][0]["text"]
    assert "1) P-1023" in text and "2) P-2001" in text
