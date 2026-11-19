"""critic 되돌림·상한·예산 — 그리고 단언이 실제로 실패할 수 있는지(graph_spec 한도를 바꾸면 기대값과 어긋나는지) 변조 시험."""
from __future__ import annotations

from .conftest import expect_errors, run_graph, scenario
from .fakes import Step
from .scenarios import OK1, OK2, BAD_ID, build, g


def _run(sid, patch_spec, extra_patch=None, mutate=None):
    llms, up, req, patch = build(sid)
    for path, v in {**patch, **(extra_patch or {})}.items():
        patch_spec(list(path), v)
    if mutate:
        mutate(llms)
    return run_graph(llms, up, req), llms


def test_one_regen_then_pass(patch_spec):
    r, _ = _run("S1-partial", patch_spec)
    assert r["final"]["loop_count"] == 1 and r["events"][-1]["needs_check"] is False


def test_over_limit_becomes_needs_check(patch_spec):
    r, llms = _run("S1-limit", patch_spec)
    assert r["final"]["loop_count"] == 2 and r["events"][-1]["needs_check"] is True
    assert sum(1 for s in llms.seen if s["role"] == "gen") == 3        # 첫 생성 + 재생성 2회


def test_mutation_regen_limit_3_breaks_expectation(patch_spec):
    """critic 상한을 3으로 바꾸면 S1-limit 기대값(loop_count 2)과 경로가 어긋나야 한다 → 테스트가 상한을 실제로 잡는다."""
    sc = scenario("S1-limit")
    r, _ = _run("S1-limit", patch_spec, {("limits", "s1_s3_regen_total"): 3})
    assert r["path"] != sc["path"]
    assert any("loop_count 3" in e for e in expect_errors("S1-limit", sc["expect"], r))


def test_mutation_s4_regen_per_variant_2_breaks_expectation(patch_spec):
    sc = scenario("S4")
    r, _ = _run("S4", patch_spec, {("limits", "s4_regen_per_variant"): 2})
    assert r["path"] != sc["path"]


def test_mutation_min_budget_breaks_s4_budget(patch_spec):
    sc = scenario("S4-budget")
    r, _ = _run("S4-budget", patch_spec, {("limits", "min_budget_s_for_regen"): 10},
                mutate=lambda l: l.gen.append(g(("린넨 레귤러 셔츠", "린넨 레귤러 셔츠의 여름 {r}"))))
    assert expect_errors("S4-budget", sc["expect"], r) != []


def test_no_regen_when_budget_below_25s(patch_spec):
    """S1-partial 과 같은 보류지만 critic 시점 남은 예산 < 25초 → 재생성하지 않고 확인 필요."""
    def slow(llms):
        llms.gen = [Step(fn=g(OK1, BAD_ID).fn, advance=70)]           # 생성 중 70초 → 남은 20초
    r, llms = _run("S1-partial", patch_spec, mutate=slow)
    assert r["path"] == ["router", "product_agent", "critic", "responder", "__end__"]
    assert r["events"][-1]["needs_check"] is True and r["events"][-1]["citations"] == ["P-1023"]
    assert not any(e.get("status") == "retry" for e in r["events"])


def test_c5_research_only_with_40s_budget(patch_spec):
    """C-5 만 남음 + 남은 예산 ≥ 40초 → 검색 단계를 1회 더(critique.research). 재검색에서 근거를 얻으면 통과."""
    def script(llms):
        from .scenarios import S1_SEARCH
        llms.search = ["완료"] + list(S1_SEARCH)                        # 1차 검색: 툴 없이 끝남(근거 0)
        llms.gen = [g(OK1, OK2)]
    r, _ = _run("S1", patch_spec, mutate=script)
    assert r["path"] == ["router", "product_agent", "critic", "product_agent", "critic", "responder", "__end__"]
    passes = [t for t in r["trace"] if t["node"] == "product_agent"]
    assert passes[1]["tool_calls"] == 2 and r["events"][-1]["needs_check"] is False


def test_c5_no_research_between_25_and_40s(patch_spec):
    def script(llms):
        from .fakes import router_json
        from .scenarios import S1_ENT
        llms.router = [Step(msg=router_json("S1", **S1_ENT), advance=55)]   # 남은 35초: 재생성 예산은 있으나 재검색 예산 없음
        llms.search = ["완료"]
    r, _ = _run("S1", patch_spec, mutate=script)
    assert r["path"] == ["router", "product_agent", "critic", "responder", "__end__"]
    assert r["events"][-1]["needs_check"] is True
