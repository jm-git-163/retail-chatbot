"""check_agent_graph.py 음성 시험 — 정본·설계서 사본을 변조해 검사기가 기대한 검사에서 FAIL 하는지 확인한다.

A1~A9: 기존 변조(개정 전부터), M1~M12: qc-chief 검수관 변조(mut.py와 같은 변조), X1~X18: 개정 1 검사별 변조, X19~X25: 개정 2(혼합안) 변조,
E·V·U: 이벤트 순서 규칙·이벤트 스키마·END 판정 함수 단위 음성 시험.
사본은 P3_설계/agent 와 설계서만 만든다(계약·W1-P3-01 은 저장소 원본을 읽는다 — 검사기 ref_root 규칙).
사용: uv run --with langgraph==1.2.19 --with jsonschema==4.26.0 --with pyyaml==6.0.3 app/tools/test_check_agent_graph.py
"""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_agent_graph as cg  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SPEC = "P3_설계/agent/graph_spec.json"
DOC = "P3_설계/W1-P3-04_에이전트그래프설계서.md"
TOOLS = "P3_설계/agent/tools"


def jedit(rel, fn):
    def f(root: Path):
        p = root / rel
        d = json.loads(p.read_text(encoding="utf-8"))
        fn(d)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return f


def sub(rel, old, new, count=1):
    def f(root: Path):
        p = root / rel
        t = p.read_text(encoding="utf-8")
        assert old in t, (rel, old[:50])
        p.write_text(t.replace(old, new, count), encoding="utf-8")
    return f


def drop_doc_rows(pattern):
    def f(root: Path):
        p = root / DOC
        t = p.read_text(encoding="utf-8")
        p.write_text("\n".join(line for line in t.splitlines() if not re.match(pattern, line)), encoding="utf-8")
    return f


def keep_scen(ids):
    return lambda d: d.update(scenarios=[s for s in d["scenarios"] if s["id"] in ids])


def drop_scen(sid):
    return lambda d: d.update(scenarios=[s for s in d["scenarios"] if s["id"] != sid])


def set_expect(sid, **kw):
    def fn(d):
        for s in d["scenarios"]:
            if s["id"] == sid:
                s["expect"].update(kw)
    return fn


def rename_scen(old, new):
    def fn(d):
        for s in d["scenarios"]:
            if s["id"] == old:
                s["id"] = new
    return fn


def del_prop(path_keys, key):
    def fn(d):
        x = d
        for k in path_keys:
            x = x[k]
        del x[key]
    return fn


CASES = [
    # ---- 기존 9건(개정 전과 같은 변조)
    ("A1 툴 입력 스키마 type 오타(strin)", [jedit(f"{TOOLS}/search_hybrid.json", lambda d: d["input_schema"]["properties"]["query"].update(type="strin"))], "T1"),
    ("A2 툴 예시 출력이 스키마 위반(price 문자열)", [jedit(f"{TOOLS}/get_products.json", lambda d: d["examples"]["output"]["items"][0].update(price="36000원"))], "T1"),
    ("A3 오류 예시 code 가 enum 밖", [jedit(f"{TOOLS}/get_promotions.json", lambda d: d["examples"]["error"]["error"].update(code="OOPS"))], "T1"),
    ("A4 워커가 계약 없는 툴 사용", [jedit(SPEC, lambda d: d["nodes"]["faq_agent"]["tools"].append("web_search"))], "T1"),
    ("A5 critic 재생성 상한 2→3(명세 경로와 어긋남)", [jedit(SPEC, lambda d: d["limits"].update(s1_s3_regen_total=3))], "S1"),
    ("A6 S4 안별 상한 1→0", [jedit(SPEC, lambda d: d["limits"].update(s4_regen_per_variant=0))], "S1"),
    ("A7 명세 시나리오 경로에서 critic 누락", [jedit(SPEC, lambda d: d["scenarios"][0].update(path=["router", "product_agent", "responder", "__end__"]))], "S1"),
    ("A8 router 다음 노드에서 clarify 제거(간선 불일치)", [jedit(SPEC, lambda d: d["nodes"]["router"]["next"].remove("clarify"))], "G1"),
    ("A9 설계서 경로 표 변조", [sub(DOC, "| S3 | 정책 FAQ — 근거 충분(TBD-06 규칙 통과) | `router → faq_agent → critic → responder → __end__` |",
                                 "| S3 | 정책 FAQ — 근거 충분(TBD-06 규칙 통과) | `router → faq_agent → responder → __end__` |")], "D1"),
    # ---- 검수관 변조 12건(mut.py 와 같은 내용)
    ("M1 S2 시나리오를 spec·설계서 둘 다에서 삭제", [jedit(SPEC, drop_scen("S2")), drop_doc_rows(r"^\| S2 \|")], "S0"),
    ("M2 S1 하나만 남기고 전부 삭제(spec·doc)", [jedit(SPEC, keep_scen({"S1"})), drop_doc_rows(r"^\| (S2|S3|S4|S1-|S3-|S4-|OOS|CLARIFY)")], "S0"),
    ("M3 노드 모델 별칭 chat-large→gpt-4o", [jedit(SPEC, lambda d: d["nodes"]["product_agent"].update(model="gpt-4o"))], "N1"),
    ("M4 노드 timeout 75→400", [jedit(SPEC, lambda d: d["nodes"]["faq_agent"].update(timeout_s=400))], "N1"),
    ("M5 툴 upstream 존재하지 않는 엔드포인트", [jedit(f"{TOOLS}/search_hybrid.json", lambda d: d.update(upstream="retrieval-service POST /search/nonexistent"))], "T2"),
    ("M6 툴 출력 필드 doc_id→docId(스키마+예시 동시)", [sub(f"{TOOLS}/search_hybrid.json", '"doc_id"', '"docId"', 3)], "T2"),
    ("M7 설계서 §5.3 상한 2회→5회 문구", [sub(DOC, "| S1~S3 재생성 합계 | **2회**", "| S1~S3 재생성 합계 | **5회**")], "L1"),
    ("M8 설계서 Mermaid 간선 삭제(critic→responder)", [sub(DOC, "\tcritic -.-> responder;\n", "")], "G2"),
    ("M9 deadline_s·min_budget 0", [jedit(SPEC, lambda d: d["limits"].update(deadline_s=0, min_budget_s_for_regen=0))], "L1"),
    ("M10 툴 output_schema 를 빈 스키마 {}", [jedit(f"{TOOLS}/get_promotions.json", lambda d: d.update(output_schema={}))], "T3"),
    ("M11 설계서 §2 상태 표에서 loop_count 행 삭제", [sub(DOC, "| loop_count | `int` |", "| xx_removed | `int` |")], "N2"),
    ("M12 router_confidence_min 0.6→0.99", [jedit(SPEC, lambda d: d["limits"].update(router_confidence_min=0.99))], "L1"),
    # ---- 개정 1 검사별 변조
    ("X1 템플릿 노드 이벤트 이름 clarify(AgentEvent.node 밖)", [jedit(SPEC, lambda d: d["nodes"]["clarify"].update(event_node="clarify"))], "E2"),
    ("X2 clarify → done.intent 'clarify'(Intent 밖)", [jedit(SPEC, lambda d: d["event_intent_map"].update(clarify="clarify"))], "E2"),
    ("X3 search_hybrid 출력에서 bm25_rank 삭제", [jedit(f"{TOOLS}/search_hybrid.json", del_prop(["output_schema", "properties", "hits", "items", "properties"], "bm25_rank"))], "T2"),
    ("X4 get_promotions active 를 툴 계층 채움 목록에서 삭제", [jedit(f"{TOOLS}/get_promotions.json", lambda d: d.update({"x-filled-by-tool": ["missing_ids"]}))], "T2"),
    ("X5 입력 매핑 max_price→query:maxPrize(없는 파라미터)", [jedit(f"{TOOLS}/get_products.json", lambda d: d["x-api-mapping"].update(max_price="query:maxPrize"))], "T2"),
    ("X6 입력 매핑 누락(get_promotions.at)", [jedit(f"{TOOLS}/get_promotions.json", lambda d: d["x-api-mapping"].pop("at"))], "T2"),
    ("X7 오류 코드 DEGRADED 재추가(HTTP 매핑 없음)", [jedit(f"{TOOLS}/error.schema.json", lambda d: d["properties"]["error"]["properties"]["code"]["enum"].append("DEGRADED"))], "T1"),
    ("X8 오류 예시 retryable 이 매핑과 다름(UPSTREAM_ERROR false)", [jedit(f"{TOOLS}/search_graph.json", lambda d: d["examples"]["error"]["error"].update(retryable=False))], "T1"),
    ("X9 copywriter 안별 타임아웃 20→30(P3-01 ⑦과 어긋남)", [jedit(SPEC, lambda d: d["nodes"]["copywriter_agent"].update(timeout_s_per_variant=30))], "L2"),
    ("X10 생성 60→90초(P3-01 ④와 어긋남, 설계서 §5.3도)", [jedit(SPEC, lambda d: d["limits"].update(generation_s=90))], "L2"),
    ("X11 S1-limit expect needs_check 뒤집기", [jedit(SPEC, set_expect("S1-limit", needs_check=False))], "S1"),
    ("X12 S1-partial 재생성 툴 호출 기대 1(재사용 규칙 위반)", [jedit(SPEC, set_expect("S1-partial", retry_tool_calls=1))], "S1"),
    ("X13 S4-budget 제외 사유 기대 변조", [jedit(SPEC, set_expect("S4-budget", variant_reasons={"3": "수치 불일치"}))], "S1"),
    ("X14 S4 를 S4x 로 개명(spec·doc) — 필수 시나리오 누락", [jedit(SPEC, rename_scen("S4", "S4x")), sub(DOC, "| S4 | 홍보 문구 3안", "| S4x | 홍보 문구 3안")], "S0"),
    ("X15 상태에 없는 필드를 노드가 씀", [jedit(SPEC, lambda d: d["nodes"]["critic"]["writes"].append("draft"))], "N2"),
    ("X16 설계서 §3 툴 칸 변조(get_categories 삭제)", [sub(DOC, "| chat-large(생성) | `get_categories`, `get_products`, `search_hybrid` |", "| chat-large(생성) | `get_products`, `search_hybrid` |")], "N1"),
    ("X17 limits 키 추가(설계서 §5.3 에 없음)", [jedit(SPEC, lambda d: d["limits"].update(new_cap=3))], "L1"),
    ("X18 리듀서 이름 변조(passed_units → overwrite)", [jedit(SPEC, lambda d: d["state"].update(passed_units="overwrite"))], "N2"),
    # ---- 개정 2(혼합안) 검사별 변조
    ("X19 검색 단계 recursion_limit 5N+6 규칙 위반(26→25, 한도 안 종료값 5N+5)", [jedit(SPEC, lambda d: d["nodes"]["product_agent"].update(search_recursion_limit=25))], "L2"),
    ("X20 모델 호출 한도 ≠ N+1(5→9)", [jedit(SPEC, lambda d: d["nodes"]["promo_agent"].update(model_call_limit=9))], "L2"),
    ("X21 설계서 §3 검색 단계 모델 변조(chat-small→chat-large)", [sub(DOC, "| chat-small · 툴 ≤ 2 · 모델 ≤ 3 · recursion 16 · 15초 |", "| chat-large · 툴 ≤ 2 · 모델 ≤ 3 · recursion 16 · 15초 |")], "N1"),
    ("X22 워커 search_s 를 개정 전 5초로(P3-01 ③ 15초와 어긋남)", [jedit(SPEC, lambda d: d["nodes"]["faq_agent"].update(search_s=5))], "L2"),
    ("X23 limits.search_stage_s 15→5", [jedit(SPEC, lambda d: d["limits"].update(search_stage_s=5))], "L2"),
    ("X24 S1-searchfail expect needs_check 뒤집기", [jedit(SPEC, set_expect("S1-searchfail", needs_check=False))], "S1"),
    ("X25 툴 timeout_s 5→15(P3-01 툴 호출 1회 5초와 어긋남)", [jedit(f"{TOOLS}/get_categories.json", lambda d: d.update(timeout_s=15))], "L2"),
]


def run(muts) -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        shutil.copytree(ROOT / "P3_설계/agent", root / "P3_설계/agent")
        shutil.copy(ROOT / DOC, root / DOC)
        for m in muts:
            m(root)
        buf = io.StringIO()
        with redirect_stdout(buf):
            try:
                cg.main(["--root", str(root)])
            except Exception as e:  # noqa: BLE001  — 검사기가 죽어도 FAIL로 본다(X0)
                print(f"| X0 예외 | FAIL | {type(e).__name__}: {e} |")
        return [line.split("|")[1].strip().split(" ")[0] for line in buf.getvalue().splitlines() if "| FAIL |" in line]


def main() -> int:
    ok = True
    print("| 사례 | 기대 FAIL | FAIL한 검사 | 판정 |\n|---|---|---|---|")
    base = run([])
    print(f"| 원본 | (없음) | {','.join(base) or '-'} | {'OK' if not base else 'NG'} |")
    ok &= not base
    hit = 0
    for name, muts, want in CASES:
        fails = run(muts)
        good = want in fails
        hit += good
        ok &= good
        print(f"| {name} | {want} | {','.join(fails) or '-'} | {'탐지' if good else '미탐지'} |")
    # 이벤트 순서 규칙(E1) 단위 음성 시험
    bad_seqs = {
        "citation 뒤 token": [{"type": "token", "seq": 0}, {"type": "citation"}, {"type": "token", "seq": 1}, {"type": "done"}],
        "done 2회": [{"type": "token", "seq": 0}, {"type": "done"}, {"type": "done"}],
        "done 마지막 아님": [{"type": "done"}, {"type": "agent"}],
        "seq 역순": [{"type": "token", "seq": 1}, {"type": "token", "seq": 0}, {"type": "done"}],
    }
    for name, evs in bad_seqs.items():
        good = bool(cg.event_rules(evs))
        hit += good
        ok &= good
        print(f"| E 규칙: {name} | E1 | {'위반 검출' if good else '-'} | {'탐지' if good else '미탐지'} |")
    # 이벤트 스키마(E2) 단위 음성 시험 — chat.yaml StreamEvent
    v = cg.stream_event_validator(cg.load_oas(ROOT))
    good_done = {"type": "done", "intent": "S1", "citations": [], "needs_check": False, "request_id": "r"}
    bad_events = {
        "done 에 request_id 없음": {k: x for k, x in good_done.items() if k != "request_id"},
        "done.intent = clarify": {**good_done, "intent": "clarify"},
        "done.variants 가 숫자 배열": {**good_done, "variants": [3]},
        "citation 에 kind·title 없음": {"type": "citation", "id": "P-1023"},
        "agent.node = clarify": {"type": "agent", "node": "clarify", "status": "start"},
        "token.variant = 4": {"type": "token", "seq": 0, "text": "x", "variant": 4},
    }
    pos = not cg.validate_events([good_done], v)
    print(f"| V 양성: 정상 done | (통과) | {'적합' if pos else '부적합'} | {'OK' if pos else 'NG'} |")
    ok &= pos
    for name, ev in bad_events.items():
        good = bool(cg.validate_events([ev], v))
        hit += good
        ok &= good
        print(f"| V 스키마: {name} | E2 | {'위반 검출' if good else '-'} | {'탐지' if good else '미탐지'} |")
    # END 판정(S1) 단위 음성 시험
    end_cases = {"마지막 updates 가 critic": (True, "critic"), "스트림 예외로 중단": (False, "responder"), "updates 없음": (True, None)}
    for name, (completed, last) in end_cases.items():
        good = cg.end_marker(completed, last) != "__end__"
        hit += good
        ok &= good
        print(f"| U END 판정: {name} | S1 | {cg.end_marker(completed, last)} | {'탐지' if good else '미탐지'} |")
    total = len(CASES) + len(bad_seqs) + len(bad_events) + len(end_cases)
    print(f"\n탐지 {hit}/{total} · 종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
