"""critic — 규칙 노드(모델 없음). 설계서 §5.1 최종 단계·§5.3 상한·§5.4 되돌림.

① held 가 있으면 상한·예산 안에서 되돌림(S1~S3 합계 2회, S4 안마다 1회, 남은 예산 ≥ 25초, C-5 만 남았으면 재검색 예산 ≥ 40초)
② 없거나 상한이면 사실 단위 0개 판정(absence 예외) → "확인할 수 없습니다 + 상담원 연결"
③ 인용 확정: 통과한 사실 단위의 evidence_ids → retrieved → Citation(chat.yaml: id·kind·title 필수)
"""
from __future__ import annotations

from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from .. import spec
from ..context import ctx_of
from ..state import seqno
from .workers import emit


def citations_for(state: dict, units: list[dict]) -> list[dict]:
    by_id = {e["id"]: e for e in state.get("retrieved", [])}
    out: list[dict] = []
    for u in units:
        for eid in u.get("evidence_ids", []):
            e = by_id.get(eid)
            if not e or any(c["id"] == eid for c in out):
                continue                     # AC-FR14-2: 저장소(이번 요청 조회 결과)에 없는 ID 는 인용하지 않는다
            c = {"id": eid, "kind": e["kind"], "title": e["title"]}
            if e.get("source"):
                c["source"] = e["source"]
            if e.get("snippet"):
                c["snippet"] = e["snippet"][:200]
            if e.get("card"):
                c["card"] = e["card"]
            if e.get("path"):
                c["path"] = e["path"]
            out.append(c)
    return out


async def critic(state: dict, config: RunnableConfig) -> Any:
    ctx = ctx_of(config)
    lim = spec.limits()
    cnode = spec.node("critic")["event_node"]
    emit({"type": "agent", "node": cnode, "status": "start"})
    wname = state["scenario"]
    n0 = seqno(state)
    held = state.get("held_units") or []
    remaining = ctx.remaining()
    budget_ok = remaining >= lim["min_budget_s_for_regen"]
    upd: dict[str, Any] = {"trace": [{"node": "critic", "remaining_s": round(remaining, 1)}]}
    handoff = ctx.settings.handoff_text

    if spec.node(wname)["unit"] == "variant":
        retries = dict(state.get("variant_retries") or {})
        regen, excl, warns = [], {}, []
        for h in held:
            v = h["unit"]["variant"]
            if retries.get(str(v), 0) < lim["s4_regen_per_variant"] and budget_ok:
                regen.append(v)
            else:
                reason = (h.get("detail") or h["rule"]) if retries.get(str(v), 0) >= lim["s4_regen_per_variant"] else "시간 예산 초과"
                excl[str(v)] = {"variant": v, "status": "excluded", "reason": reason}
                if h["rule"] == "C-2" or reason == "시간 예산 초과":
                    warns.append(f"안 {v}: {reason}")          # AC-FR10-2 불일치 경고는 done.warnings 에도
        if regen:
            for v in regen:
                retries[str(v)] = retries.get(str(v), 0) + 1
            emit({"type": "agent", "node": cnode, "status": "retry"})
            return Command(goto=wname, update={**upd, "variant_retries": retries, "variants": excl, "warnings": warns,
                                                "critique": {"action": "regenerate", "variants": regen, "research": False}})
        passed = state.get("passed_units") or []
        upd.update({"variants": excl, "warnings": warns, "critique": {"action": "pass"},
                    "needs_check": not any(u.get("kind") == "fact" for u in passed)})   # 3안 모두 제외 → 확인 필요
        cites = citations_for(state, passed)
    else:
        loops = state.get("loop_count", 0)
        only_c5 = bool(held) and all(h["rule"] == "C-5" for h in held)
        research_ok = remaining >= lim["min_budget_s_for_regen"] + lim["search_stage_s"]
        if held and loops < lim["s1_s3_regen_total"] and budget_ok and (research_ok or not only_c5):
            emit({"type": "agent", "node": cnode, "status": "retry"})
            return Command(goto=wname, update={**upd, "loop_count": loops + 1,
                                                "critique": {"action": "regenerate", "research": only_c5 and research_ok}})
        passed = state.get("passed_units") or []
        facts = [u for u in passed if u.get("kind") == "fact"]
        absence = any(u.get("kind") == "absence" for u in passed)
        if held:                                  # 상한·예산 도달: 보류 단위 자리에 확인 필요(S1-limit, S1-searchfail)
            text = (f"일부 내용은 확인이 필요해 안내하지 못했어요. {handoff}" if facts or absence
                    else f"확인할 수 없습니다. {handoff}")
            emit({"type": "token", "seq": n0, "text": text})
            upd["trace"] = [{**upd["trace"][0], "tokens": 1}]
            upd["needs_check"] = True
            cites = citations_for(state, facts)
        elif not facts and not absence:            # 사실 단위 0개(AC-FR14-3·AC-FR08-1)
            emit({"type": "token", "seq": n0, "text": f"확인할 수 없습니다. {handoff}"})
            upd["trace"] = [{**upd["trace"][0], "tokens": 1}]
            upd["needs_check"] = True
            cites = []
        else:
            cites = citations_for(state, facts)
            upd["needs_check"] = bool(facts) and not cites   # 사실 단위가 있는데 인용이 비면 확인 필요(AC-FR14-3)
        upd["critique"] = {"action": "pass"}
    for c in cites:
        emit({"type": "citation", **c})
    upd["citations"] = cites
    emit({"type": "agent", "node": cnode, "status": "end"})
    return Command(goto="responder", update=upd)


critic.__annotations__["return"] = Command[Literal[tuple(spec.node("critic")["next"])]]  # type: ignore[misc]
