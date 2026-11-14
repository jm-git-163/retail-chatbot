"""W1-P3-04 에이전트 그래프 설계 검증 — 실제 LangGraph StateGraph 위에서 스텁 노드로 시나리오를 실행한다.

정본: P3_설계/agent/graph_spec.json(노드·라우팅·상한·시나리오 경로), P3_설계/agent/tools/*.json(툴 계약)
검사
  T  툴 스키마: JSON Schema 2020-12 메타스키마 적합, 예시 input/output/error 가 스키마에 맞음, 워커가 쓰는 툴 = 계약 파일
  G  그래프: graph_spec 대로 StateGraph + Command 라우팅을 만들고 컴파일, LangGraph가 그린 간선 = 명세 간선
  S  시나리오 10개: 실제 실행 경로 = 명세 경로, END 도달, 루프 상한(S1~S3 합계 2·S4 안마다 1), 결과(needs_check·variants)
  E  이벤트 순서(W1-P3-01 §6.1): done 정확히 1회·마지막, citation 은 마지막 token 뒤, token seq 증가
  D  설계서 시나리오 경로 표 = graph_spec
사용: uv run --with langgraph==1.2.19 --with jsonschema==4.26.0 app/tools/check_agent_graph.py [--root 루트] [--json 결과]
"""
from __future__ import annotations

import json
import operator
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from jsonschema import Draft202012Validator
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command


def merge_by_id(a: list[dict], b: list[dict]) -> list[dict]:
    """근거·인용 리듀서: id 기준 중복 제거, 나중 값 우선."""
    out = {x["id"]: x for x in a}
    out.update({x["id"]: x for x in b})
    return list(out.values())


class State(TypedDict, total=False):
    messages: Annotated[list, operator.add]
    request: dict
    intent: str
    scenario: str
    retrieved: Annotated[list[dict], merge_by_id]
    facts: Annotated[list[dict], merge_by_id]
    draft: dict
    critique: dict
    loop_count: int
    variant_retries: dict
    citations: Annotated[list[dict], merge_by_id]
    needs_check: bool
    trace: Annotated[list[dict], operator.add]


def load(root: Path):
    spec = json.loads((root / "P3_설계/agent/graph_spec.json").read_text(encoding="utf-8"))
    tools = {p.stem: json.loads(p.read_text(encoding="utf-8"))
             for p in (root / "P3_설계/agent/tools").glob("*.json") if p.stem != "error.schema"}
    err = json.loads((root / "P3_설계/agent/tools/error.schema.json").read_text(encoding="utf-8"))
    return spec, tools, err


# ---------------------------------------------------------------- 스텁 노드(동작 규칙은 설계서 §3~§5와 같다)
def build(spec: dict):
    limits, routes = spec["limits"], spec["routes"]
    workers = [n for n, v in spec["nodes"].items() if v["kind"] == "worker"]

    def emit(ev: dict) -> None:
        get_stream_writer()(ev)

    def seqno(state: State) -> int:
        return sum(1 for t in state.get("trace", []) for _ in range(t.get("tokens", 0)))

    def router(state: State, config) -> Any:
        sc = config["configurable"]["scenario"]
        emit({"type": "agent", "node": "router", "status": "start"})
        req = state["request"]
        if sc.get("out_of_scope_keyword"):
            intent = "out_of_scope"
        elif sc["intent"] == "S4" and req["user_type"] == "customer":
            intent = "out_of_scope"                      # AC-FR19-2: 분류 뒤 판정
        elif sc.get("ambiguous"):
            intent = "clarify"                           # AC-FR20-2
        else:
            intent = sc["intent"]
        emit({"type": "agent", "node": "router", "status": "end", "intent": intent if intent != "clarify" else sc["intent"]})
        return Command(goto=routes[intent], update={"intent": intent, "scenario": routes[intent], "loop_count": 0,
                                                       "variant_retries": {}, "trace": [{"node": "router"}]})

    def worker(name: str):
        def fn(state: State, config) -> Any:
            sc = config["configurable"]["scenario"]
            emit({"type": "agent", "node": name, "status": "start"})
            n = seqno(state)
            emitted = 0
            draft: dict = {"units": [], "held": []}
            if spec["nodes"][name]["unit"] == "variant":
                plan = sc["variants"]                    # ["ok", "regenerated", "excluded"]
                retries = state.get("variant_retries", {})
                round_ = 1 + max(retries.values(), default=0)
                for i, st in enumerate(plan, start=1):
                    done_before = state.get("draft", {}).get("passed", [])
                    if i in done_before:
                        continue
                    passes = st == "ok" or (st == "regenerated" and round_ >= 2)
                    if passes:
                        emit({"type": "token", "seq": n + emitted, "text": f"안{i}", "variant": i})
                        emitted += 1
                        draft["units"].append(i)
                    else:
                        draft["held"].append(i)
                draft["passed"] = sorted(set(state.get("draft", {}).get("passed", [])) | set(draft["units"]))
            else:
                fail_now = state.get("loop_count", 0) < sc.get("critic_failures", 0)
                if sc.get("evidence", True) and not fail_now:
                    emit({"type": "token", "seq": n, "text": "검증된 문장"})
                    emitted = 1
                    draft["units"].append("s")
                elif fail_now:
                    draft["held"].append("s")
            ev = [{"id": f"EV-{name}"}] if sc.get("evidence", True) else []
            return Command(goto="critic", update={"draft": draft, "retrieved": ev, "trace": [{"node": name, "tokens": emitted}]})
        fn.__name__ = name
        fn.__annotations__["return"] = Command[Literal["critic"]]
        return fn

    def critic(state: State, config) -> Any:
        sc = config["configurable"]["scenario"]
        emit({"type": "agent", "node": "critic", "status": "start"})
        worker_name = state["scenario"]
        draft = state.get("draft", {})
        n = seqno(state)
        upd: dict = {"trace": [{"node": "critic"}]}
        if spec["nodes"][worker_name]["unit"] == "variant":
            retries = dict(state.get("variant_retries", {}))
            regen = [v for v in draft.get("held", []) if retries.get(str(v), 0) < limits["s4_regen_per_variant"]]
            if regen:
                for v in regen:
                    retries[str(v)] = retries.get(str(v), 0) + 1
                emit({"type": "agent", "node": "critic", "status": "retry"})
                return Command(goto=worker_name, update={**upd, "variant_retries": retries,
                                                         "critique": {"action": "regenerate", "variants": regen}})
            excluded = [v for v in draft.get("held", [])]
            upd["critique"] = {"action": "pass", "excluded": excluded}
            upd["needs_check"] = len(draft.get("passed", [])) == 0
        else:
            loops = state.get("loop_count", 0)
            if draft.get("held") and loops < limits["s1_s3_regen_total"]:
                emit({"type": "agent", "node": "critic", "status": "retry"})
                return Command(goto=worker_name, update={**upd, "loop_count": loops + 1, "critique": {"action": "regenerate"}})
            passed_any = any(t.get("tokens", 0) for t in state.get("trace", []))
            if draft.get("held") or not passed_any:      # 상한 도달 또는 C-5로 사실 문장 0개
                emit({"type": "token", "seq": n, "text": "확인 필요 — 상담원 연결 안내"})
                upd["trace"] = [{"node": "critic", "tokens": 1}]
                upd["needs_check"] = True
            else:
                upd["needs_check"] = False
            upd["critique"] = {"action": "pass"}
        cites = [{"id": e["id"]} for e in state.get("retrieved", [])] if not upd.get("needs_check") or spec["nodes"][worker_name]["unit"] == "variant" else []
        for c in cites:
            emit({"type": "citation", **c})
        upd["citations"] = cites
        return Command(goto="responder", update=upd)

    def template(name: str, text: str):
        def fn(state: State) -> Any:
            emit({"type": "agent", "node": "responder", "status": "start"})
            emit({"type": "token", "seq": seqno(state), "text": text})
            upd = {"trace": [{"node": name, "tokens": 1}]}
            if name == "clarify":
                upd["needs_check"] = False
            return Command(goto="responder", update=upd)
        fn.__name__ = name
        fn.__annotations__["return"] = Command[Literal["responder"]]
        return fn

    def responder(state: State) -> Any:
        emit({"type": "done", "intent": state.get("intent"), "needs_check": bool(state.get("needs_check")),
              "citations": [c["id"] for c in state.get("citations", [])], "variants": state.get("critique", {}).get("excluded")})
        return Command(goto=END, update={"trace": [{"node": "responder"}]})

    router.__annotations__["return"] = Command[Literal[tuple(spec["nodes"]["router"]["next"])]]  # type: ignore[misc]
    critic.__annotations__["return"] = Command[Literal[tuple(spec["nodes"]["critic"]["next"])]]  # type: ignore[misc]
    responder.__annotations__["return"] = Command[Literal["__end__"]]

    g = StateGraph(State)
    g.add_node("router", router)
    for w in workers:
        g.add_node(w, worker(w))
    g.add_node("critic", critic)
    g.add_node("clarify", template("clarify", "어떤 상품을 말씀하시는지 골라 주세요."))
    g.add_node("out_of_scope", template("out_of_scope", "그 요청은 처리할 수 없어요. 마이페이지·상담원을 이용해 주세요."))
    g.add_node("responder", responder)
    g.add_edge(START, spec["entry"])
    return g.compile()


SCENARIO_INPUT = {
    "S1": {"intent": "S1"}, "S1-retry": {"intent": "S1", "critic_failures": 1}, "S1-limit": {"intent": "S1", "critic_failures": 99},
    "S2": {"intent": "S2"}, "S3": {"intent": "S3"}, "S3-noevidence": {"intent": "S3", "evidence": False},
    "S4": {"intent": "S4", "user_type": "marketer", "variants": ["ok", "regenerated", "excluded"]},
    "S4-customer": {"intent": "S4", "user_type": "customer", "variants": ["ok", "ok", "ok"]},
    "OOS": {"intent": "S1", "out_of_scope_keyword": True}, "CLARIFY": {"intent": "S2", "ambiguous": True},
}
EXPECT = {"S1-limit": {"needs_check": True}, "S3-noevidence": {"needs_check": True, "citations": 0},
          "S4": {"variants": [3]}, "S1": {"needs_check": False}}


def run_scenario(app, spec, sid) -> dict:
    sc = SCENARIO_INPUT[sid]
    req = {"user_type": sc.get("user_type", "customer"), "request_id": f"sim-{sid}"}
    path, events, final = [], [], {}
    cfg = {"recursion_limit": spec["limits"]["graph_recursion_limit"], "configurable": {"scenario": sc}}
    for mode, chunk in app.stream({"request": req, "messages": []}, cfg, stream_mode=["updates", "custom"]):
        if mode == "updates":
            for node, upd in chunk.items():
                path.append(node)
                if isinstance(upd, dict):
                    final.update({k: v for k, v in upd.items() if k in ("loop_count", "variant_retries", "needs_check", "citations")})
        else:
            events.append(chunk)
    path.append("__end__" if events and events[-1]["type"] == "done" else "?")
    return {"path": path, "events": events, "final": final}


def event_rules(events: list[dict]) -> list[str]:
    bad = []
    types = [e["type"] for e in events]
    if types.count("done") != 1 or types[-1] != "done":
        bad.append("done 1회·마지막 아님")
    if "citation" in types:
        first_c = types.index("citation")
        if "token" in types[first_c:]:
            bad.append("citation 뒤 token")
    seqs = [e["seq"] for e in events if e["type"] == "token"]
    if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
        bad.append(f"token seq {seqs}")
    return bad


def main(argv: list[str]) -> int:
    root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else Path(__file__).resolve().parents[2]
    spec, tools, err = load(root)
    C: list[tuple[str, bool, str]] = []

    # T
    t_bad = []
    try:
        Draft202012Validator.check_schema(err)
    except Exception as e:  # noqa: BLE001
        t_bad.append(f"error.schema:{e}")
    for name, t in tools.items():
        invalid = set()
        for k in ("input_schema", "output_schema"):
            try:
                Draft202012Validator.check_schema(t[k])
            except Exception as e:  # noqa: BLE001
                t_bad.append(f"{name}.{k}:{str(e).splitlines()[0][:80]}")
                invalid.add(k)
        for k, key, sch in (("input", "input_schema", t["input_schema"]), ("output", "output_schema", t["output_schema"]), ("error", None, err)):
            if key in invalid:
                continue  # 스키마 자체가 잘못되면 예시 검증은 의미가 없다(위에서 이미 FAIL)
            errs = list(Draft202012Validator(sch).iter_errors(t["examples"][k]))
            if errs:
                t_bad.append(f"{name}.examples.{k}:{errs[0].message[:80]}")
    used = {x for n in spec["nodes"].values() for x in n["tools"]}
    if used != set(tools):
        t_bad.append(f"워커 툴 {sorted(used)} ≠ 계약 {sorted(tools)}")
    C.append(("T1 툴 스키마(2020-12)·예시 적합·워커 툴 = 계약", not t_bad, ",".join(t_bad) or f"{len(tools)}개 + 공통 오류"))

    # G
    try:
        app = build(spec)
        mer = app.get_graph().draw_mermaid()
        drawn = set(re.findall(r"^\s*(\w+)\s*-\.?->\s*(\w+);?", mer, re.M)) | set(re.findall(r"^\s*(\w+)\s*-\.\s*&nbsp;.*?&nbsp;\s*\.->\s*(\w+)", mer, re.M))
        drawn = {(a, b) for a, b in drawn if a != "__start__"}
        want = {(n, x) for n, v in spec["nodes"].items() for x in v["next"]}
        C.append(("G1 StateGraph 컴파일·간선 = 명세(Command[Literal] 기반)", drawn == want,
                  "일치" if drawn == want else f"그림만{sorted(drawn - want)} 명세만{sorted(want - drawn)}"))
    except Exception as e:  # noqa: BLE001
        C.append(("G1 StateGraph 컴파일·간선 = 명세(Command[Literal] 기반)", False, str(e)[:200]))
        return report(C, {}, argv)

    # S·E
    results = {}
    s_bad, e_bad = [], []
    for sc in spec["scenarios"]:
        r = run_scenario(app, spec, sc["id"])
        results[sc["id"]] = r
        if r["path"] != sc["path"]:
            s_bad.append(f"{sc['id']}: {r['path']}")
        fin = r["final"]
        if fin.get("loop_count", 0) > spec["limits"]["s1_s3_regen_total"]:
            s_bad.append(f"{sc['id']} loop_count {fin['loop_count']}")
        if any(v > spec["limits"]["s4_regen_per_variant"] for v in (fin.get("variant_retries") or {}).values()):
            s_bad.append(f"{sc['id']} variant_retries {fin['variant_retries']}")
        done = r["events"][-1] if r["events"] else {}
        exp = EXPECT.get(sc["id"], {})
        if "needs_check" in exp and done.get("needs_check") != exp["needs_check"]:
            s_bad.append(f"{sc['id']} needs_check {done.get('needs_check')}")
        if "citations" in exp and len(done.get("citations", [])) != exp["citations"]:
            s_bad.append(f"{sc['id']} citations {done.get('citations')}")
        if "variants" in exp and done.get("variants") != exp["variants"]:
            s_bad.append(f"{sc['id']} excluded {done.get('variants')}")
        e_bad += [f"{sc['id']}: {x}" for x in event_rules(r["events"])]
    C.append(("S1 시나리오 10개 경로 = 명세·END 도달·루프 상한·결과", not s_bad, "; ".join(s_bad) or f"{len(results)}/{len(spec['scenarios'])}"))
    C.append(("E1 이벤트 순서(§6.1)", not e_bad, "; ".join(e_bad) or "위반 0"))

    # D
    doc = (root / "P3_설계/W1-P3-04_에이전트그래프설계서.md")
    d_bad = []
    if doc.exists():
        rows = re.findall(r"^\| (S\d[\w-]*|OOS|CLARIFY) \| [^|]+ \| `([^`]+)` \|", doc.read_text(encoding="utf-8"), re.M)
        doc_paths = {sid: [x.strip() for x in p.split("→")] for sid, p in rows}
        for sc in spec["scenarios"]:
            if doc_paths.get(sc["id"]) != sc["path"]:
                d_bad.append(f"{sc['id']}: 문서 {doc_paths.get(sc['id'])}")
    else:
        d_bad.append("설계서 없음")
    C.append(("D1 설계서 시나리오 경로 표 = graph_spec", not d_bad, "; ".join(d_bad) or "일치"))
    return report(C, results, argv)


def report(C, results, argv) -> int:
    ok = all(c[1] for c in C)
    print("# check_agent_graph — W1-P3-04\n\n| 검사 | 결과 | 값 |\n|---|---|---|")
    for n, p, v in C:
        print(f"| {n} | {'PASS' if p else 'FAIL'} | {v[:240]} |")
    if results:
        print("\n| 시나리오 | 실행 경로 | 이벤트(종류 순) |\n|---|---|---|")
        for sid, r in results.items():
            kinds = "·".join(dict.fromkeys(e["type"] for e in r["events"]))
            print(f"| {sid} | {' → '.join(r['path'])} | {kinds} ({len(r['events'])}개) |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps({"checks": C, "results": results, "pass": ok}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
