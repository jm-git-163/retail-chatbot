"""W1-P3-04 에이전트 그래프 설계 검증 — 실제 LangGraph StateGraph 위에서 스텁 노드로 시나리오를 실행하고 계약·설계서와 대조한다.

정본: P3_설계/agent/graph_spec.json(상태·노드·라우팅·상한·시나리오), P3_설계/agent/tools/*.json(툴 계약)
대조 대상(읽기 전용): P3_설계/api/{chat,retrieval,catalog}.yaml, P3_설계/W1-P3-01_아키텍처설계서.md §4.2, 설계서(W1-P3-04)
  --root 아래에 api·W1-P3-01 이 없으면 이 스크립트가 있는 저장소의 것을 쓴다(변조 시험은 agent·설계서만 사본으로 만든다).
검사
  T1 툴 스키마: 2020-12 메타스키마, 예시(input·output*·error) 적합, 워커 툴 = 계약 파일, 오류 코드 = HTTP 매핑 표, 예시 retryable = 매핑
  T2 툴 ↔ OpenAPI: upstream 경로·메서드 존재, 입력 이름 → API 파라미터 매핑(x-api-mapping) 존재·타입, 출력 필드 = 계약 스키마(누락·추가·필수·타입·enum)
  T3 툴 input/output_schema 에 properties 가 있음(빈 스키마 금지)
  G1 graph_spec 대로 StateGraph + Command 라우팅 컴파일, LangGraph가 그린 간선 = 명세 next
  G2 설계서 §1 Mermaid 간선 = draw_mermaid() 출력 간선
  N1 설계서 §3 노드 표(출력·모델 별칭·툴·검색 단계(모델·툴/모델 호출 한도·recursion_limit)·타임아웃) = graph_spec
  N2 설계서 §2 상태 표·코드 블록 = graph_spec.state(필드·리듀서), 노드 writes ⊆ state
  L1 설계서 §5.3 상한 표(키·수치)와 §4 R-3 = graph_spec.limits
  L2 graph_spec 시간 값 = W1-P3-01 §4.2(①②③④⑤⑦·툴 호출 1회), 워커 상한 = 검색 단계+생성, copywriter = 검색 단계 + 안 3개 × 안별,
     검색 단계 한도 규칙: model_call_limit = tool_call_limit + 1, search_recursion_limit = 5·tool_call_limit + 6(W1-P3-04 §3.2 실측, 모델이 한도를 넘겨 시도하는 최악값)
  S0 필수 시나리오 ⊇ {S1,S2,S3,S4}, 명세 시나리오마다 스텁 입력 있음
  S1 시나리오: 실제 경로 = 명세 경로, END(스트림 정상 종료 + 마지막 updates = responder), 루프 상한, expect(needs_check·인용·variants·warnings·재호출)
  E1 이벤트 순서(W1-P3-01 §6.1): done 1회·마지막, citation 은 마지막 token 뒤, token seq 증가
  E2 이벤트 = chat.yaml StreamEvent 스키마(enum·필수), event_node·event_intent_map 값 = 계약 enum
  D1 설계서 §8 시나리오 경로 표 = graph_spec
사용: uv run --with langgraph==1.2.19 --with jsonschema==4.26.0 --with pyyaml==6.0.3 app/tools/check_agent_graph.py [--root 루트] [--json 결과]
"""
from __future__ import annotations

import copy
import json
import operator
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

import yaml
from jsonschema import Draft202012Validator
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command

REQUIRED_SCENARIOS = {"S1", "S2", "S3", "S4"}
SCRIPT_ROOT = Path(__file__).resolve().parents[2]
DOC_REL = "P3_설계/W1-P3-04_에이전트그래프설계서.md"


# ---------------------------------------------------------------- 리듀서(설계서 §2와 같은 이름)
def merge_by_id(a: list[dict], b: list[dict]) -> list[dict]:
    out = {x["id"]: x for x in a}
    out.update({x["id"]: x for x in b})
    return list(out.values())


def merge_variants(a: dict, b: dict) -> dict:
    return {**(a or {}), **(b or {})}


def sum_usage(a: dict, b: dict) -> dict:
    a, b = a or {}, b or {}
    return {"model": b.get("model", a.get("model")),
            "prompt_tokens": a.get("prompt_tokens", 0) + b.get("prompt_tokens", 0),
            "completion_tokens": a.get("completion_tokens", 0) + b.get("completion_tokens", 0)}


REDUCERS = {"overwrite": None, "add_messages": add_messages, "merge_by_id": merge_by_id,
            "operator.add": operator.add, "merge_variants": merge_variants, "sum_usage": sum_usage}


def make_state(spec: dict):
    fields = {}
    for k, r in spec["state"].items():
        if r not in REDUCERS:
            raise ValueError(f"알 수 없는 리듀서 {k}:{r}")
        fields[k] = Any if REDUCERS[r] is None else Annotated[Any, REDUCERS[r]]
    return TypedDict("AgentState", fields, total=False)  # type: ignore[misc]


# ---------------------------------------------------------------- 입력 읽기
def load(root: Path):
    spec = json.loads((root / "P3_설계/agent/graph_spec.json").read_text(encoding="utf-8"))
    tools = {p.stem: json.loads(p.read_text(encoding="utf-8"))
             for p in (root / "P3_설계/agent/tools").glob("*.json") if p.stem != "error.schema"}
    err = json.loads((root / "P3_설계/agent/tools/error.schema.json").read_text(encoding="utf-8"))
    return spec, tools, err


def ref_root(root: Path) -> Path:
    return root if (root / "P3_설계/api/chat.yaml").exists() else SCRIPT_ROOT


def load_oas(root: Path) -> dict:
    rr = ref_root(root)
    return {n: yaml.safe_load((rr / f"P3_설계/api/{n}.yaml").read_text(encoding="utf-8")) for n in ("chat", "retrieval", "catalog")}


def section(text: str, head_re: str) -> str:
    m = re.search(head_re, text, re.M)
    if not m:
        return ""
    level = len(m.group(0).split(" ")[0])
    rest = text[m.end():]
    n = re.search(r"^#{1,%d} " % level, rest, re.M)
    return rest[: n.start()] if n else rest


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


# ---------------------------------------------------------------- OpenAPI 3.0 → JSON Schema
def oas_to_js(x: Any) -> Any:
    if isinstance(x, list):
        return [oas_to_js(v) for v in x]
    if not isinstance(x, dict):
        return x
    if "$ref" in x:
        return {"$ref": x["$ref"].replace("#/components/schemas/", "#/$defs/")}
    out = {k: oas_to_js(v) for k, v in x.items() if k not in ("discriminator", "example", "nullable")}
    if x.get("nullable"):
        if "type" in out:
            out["type"] = [out["type"], "null"]
        if "enum" in out:
            out["enum"] = list(out["enum"]) + [None]
    return out


def stream_event_validator(oas: dict) -> Draft202012Validator:
    defs = {k: oas_to_js(v) for k, v in oas["chat"]["components"]["schemas"].items()}
    return Draft202012Validator({"$ref": "#/$defs/StreamEvent", "$defs": defs})


def validate_events(events: list[dict], validator: Draft202012Validator) -> list[str]:
    bad = []
    for i, e in enumerate(events):
        errs = list(validator.iter_errors(e))
        if errs:
            best = min(errs, key=lambda er: len(list(er.path)))
            bad.append(f"#{i} {e.get('type')}: {best.message[:90]}")
    return bad


def resolve(s: Any, comps: dict) -> Any:
    if isinstance(s, dict) and "$ref" in s:
        return resolve(comps[s["$ref"].split("/")[-1]], comps)
    return s


def types_of(s: dict) -> set | None:
    t = s.get("type")
    if t is None:
        return None
    ts = set(t if isinstance(t, list) else [t])
    if s.get("nullable"):
        ts.add("null")
    return ts


def cmp_schema(tool: dict, contract: dict, comps: dict, path: str, omitted: set, filled: set, errs: list, strict: bool = True) -> None:
    contract = resolve(contract, comps)
    tt, ct = types_of(tool), types_of(contract)
    if tt and ct and tt != ct:
        errs.append(f"{path or '$'} 타입 {sorted(tt)}≠계약 {sorted(ct)}")
    if "enum" in tool and "enum" in contract and not set(map(str, tool["enum"])) <= set(map(str, contract["enum"])):
        errs.append(f"{path or '$'} enum {tool['enum']}⊄계약 {contract['enum']}")
    if (ct and "array" in ct) or "items" in contract:
        if "items" in tool and "items" in contract:
            cmp_schema(tool["items"], contract["items"], comps, path + "[]", omitted, filled, errs, strict)
        return
    cp = contract.get("properties")
    if cp is None:
        return  # 계약이 열린 객체(additionalProperties) — 안쪽 키는 툴이 정한다
    tp = tool.get("properties", {})
    join = (lambda k: f"{path}.{k}") if path else (lambda k: k)
    for k in tp:
        if k not in cp and join(k) not in filled:
            errs.append(f"계약에 없는 필드 {join(k)}")
    if strict:
        for k in cp:
            if k not in tp and join(k) not in omitted:
                errs.append(f"계약 필드 누락 {join(k)}")
        creq = set(contract.get("required", []))
        for k in tool.get("required", []):
            if k not in creq and join(k) not in filled and k in cp:
                errs.append(f"필수 불일치 {join(k)}(계약은 선택)")
    for k in set(tp) & set(cp):
        cmp_schema(tp[k], cp[k], comps, join(k), omitted, filled, errs, strict)


def op_params(oas_doc: dict, op: dict) -> list[dict]:
    comps = oas_doc.get("components", {}).get("parameters", {})
    out = []
    for p in op.get("parameters", []):
        if "$ref" in p:
            p = comps[p["$ref"].split("/")[-1]]
        out.append(p)
    return out


def check_tool_contract(name: str, t: dict, oas: dict) -> list[str]:
    errs: list[str] = []
    up = t.get("upstream")
    if not isinstance(up, str):
        return [f"{name}: upstream 형식"]
    m = re.match(r"(retrieval-service|catalog-service)\s+(.+)", up)
    if not m:
        return [f"{name}: upstream 서비스 이름 '{up[:40]}'"]
    doc = oas["retrieval" if m.group(1) == "retrieval-service" else "catalog"]
    comps = doc["components"]["schemas"]
    ops = re.findall(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[^\s,]+)", m.group(2))
    if not ops:
        errs.append(f"{name}: upstream 연산 없음")
    found = []
    for meth, p in ops:
        op = doc.get("paths", {}).get(p, {}).get(meth.lower())
        if op is None:
            errs.append(f"{name}: {meth} {p} 계약에 없음")
        else:
            found.append(op)
    # 입력 매핑
    mapping = t.get("x-api-mapping", {})
    props = t["input_schema"].get("properties", {})
    for k in props:
        if k not in mapping:
            errs.append(f"{name}: 입력 {k} API 매핑 없음")
    for k, target in mapping.items():
        if k not in props:
            errs.append(f"{name}: 매핑 {k} 입력에 없음")
            continue
        if target == "tool":
            continue
        if target.startswith("body."):
            fld = target[5:]
            bodies = [resolve(op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {}), comps) for op in found]
            hit = [b for b in bodies if fld in b.get("properties", {})]
            if not hit:
                errs.append(f"{name}: {k}→{target} 요청 본문에 없음")
            else:
                cmp_schema(props[k], hit[0]["properties"][fld], comps, f"in.{k}", set(), set(), errs, strict=False)
        elif ":" in target:
            where, pname = target.split(":", 1)
            ps = [p for op in found for p in op_params(doc, op) if p.get("in") == where and p.get("name") == pname]
            if not ps:
                errs.append(f"{name}: {k}→{target} 파라미터 없음")
            elif where == "query":
                cmp_schema(props[k], ps[0].get("schema", {}), comps, f"in.{k}", set(), set(), errs, strict=False)
        else:
            errs.append(f"{name}: 매핑 형식 {target}")
    # 출력 필드
    xc = t.get("x-contract", {})
    omitted, filled = set(t.get("x-omitted", [])), set(t.get("x-filled-by-tool", []))
    out = t["output_schema"]
    if not xc:
        errs.append(f"{name}: x-contract 없음")
    for key, sname in xc.items():
        arr = sname.endswith("[]")
        sname = sname[:-2] if arr else sname
        if sname not in comps:
            errs.append(f"{name}: 계약 스키마 {sname} 없음")
            continue
        if key == "$":
            cmp_schema(out, comps[sname], comps, "", omitted, filled, errs)
        else:
            sub = out.get("properties", {}).get(key)
            if sub is None:
                errs.append(f"{name}: 출력 {key} 없음")
                continue
            cmp_schema(sub, {"type": "array", "items": comps[sname]} if arr else comps[sname], comps, key, omitted, filled, errs)
            for k in out.get("properties", {}):
                if k not in xc and k not in filled:
                    errs.append(f"{name}: 출력 {k} 계약 대응 없음")
    return [e if e.startswith(name) else f"{name}: {e}" for e in errs]


# ---------------------------------------------------------------- 스텁 노드(규칙 범위는 설계서 §9 표)
FAIL_REASON = {"C-1": "존재하지 않는 상품", "C-2": "수치 불일치: 가격 45,000원 ≠ 근거 39,000원", "C-3": "금지 표현", "C-4": "길이 초과", "C-5": "근거 없음"}


def build(spec: dict):
    limits, routes, nodes = spec["limits"], spec["routes"], spec["nodes"]
    workers = [n for n, v in nodes.items() if v["kind"] == "worker"]
    State = make_state(spec)

    def emit(ev: dict) -> None:
        get_stream_writer()(ev)

    def seqno(state) -> int:
        return sum(t.get("tokens", 0) for t in state.get("trace", []))

    def sc_of(config) -> dict:
        return config["configurable"]["scenario"]

    def ev_intent(state_intent: str, classified: str) -> str:
        v = spec["event_intent_map"].get(state_intent, state_intent)
        return classified if v == "$classified_intent" else v

    def router(state, config) -> Any:
        sc = sc_of(config)
        emit({"type": "agent", "node": nodes["router"]["event_node"], "status": "start"})
        req = state["request"]
        classified = sc["intent"]
        if sc.get("out_of_scope_keyword"):            # R-0 규칙 선처리
            intent = "out_of_scope"
        elif classified == "S4" and req["user_type"] == "customer":   # R-1 AC-FR19-2
            intent = "out_of_scope"
        elif sc.get("ambiguous"):                     # R-2 AC-FR20-2
            intent = "clarify"
        else:                                         # R-5 (R-3 confidence·R-4 는 스텁이 실행하지 않음)
            intent = classified
        emit({"type": "agent", "node": nodes["router"]["event_node"], "status": "end", "intent": ev_intent(intent, classified)})
        return Command(goto=routes[intent], update={"intent": intent, "classified_intent": classified, "entities": {},
                                                    "scenario": routes[intent], "loop_count": 0, "variant_retries": {},
                                                    "trace": [{"node": "router"}]})

    def tbd06_sufficient(hits: list[dict]) -> bool:
        k = limits["relevance_rank_max"]
        if hits and all(h.get("vector_rank") is None for h in hits):          # degraded: BM25 단독
            return any(h.get("bm25_rank") == 1 for h in hits)
        return any(h.get("bm25_rank") is not None and h.get("vector_rank") is not None
                   and h["bm25_rank"] <= k and h["vector_rank"] <= k for h in hits)

    def worker(name: str):
        node = nodes[name]

        def sentence_fn(state, config) -> Any:
            sc = sc_of(config)
            emit({"type": "agent", "node": node["event_node"], "status": "start"})
            n0, loop = seqno(state), state.get("loop_count", 0)
            first = loop == 0 and not state.get("held_units")
            held_in = state.get("held_units", [])
            if first:                                            # ① 검색 단계(create_agent 툴 루프, 한도 미들웨어)
                outcome_s = sc.get("search_outcome", "ok")       # ok | recursion_error | timeout → 그때까지 모은 근거만
                tool_calls = 0 if outcome_s != "ok" else min(sc.get("tool_calls", len(node["tools"])), node["tool_call_limit"])
                todo = [dict(u, id=f"u{i}") for i, u in enumerate(sc.get("units", []))]
                if name == "faq_agent" and not tbd06_sufficient(sc.get("hits", [])):
                    todo = []                                    # 관련도 미달 → 생성하지 않음(AC-FR08-1)
            else:                                                # 이어 쓰기: 보류 단위만, 근거는 state.retrieved 재사용
                outcome_s = sc.get("search_outcome", "ok")
                tool_calls = 1 if state.get("critique", {}).get("research") else 0   # C-5 재검색(검색 단계 1회 더)
                todo = [h["unit"] for h in held_in]
            have = {e["id"] for e in (sc.get("retrieved", []) if outcome_s == "ok" else [])}
            passed, held, emitted = [], [], 0
            for u in todo:
                outcome = u["attempts"][min(loop, len(u["attempts"]) - 1)]
                ev_ids = [e for e in u.get("evidence", []) if e in have]   # 코드가 retrieved 에 있는 ID만 붙인다
                kind = u.get("kind", "fact")
                if outcome.startswith("hold:"):
                    held.append({"unit": u, "rule": outcome[5:]})
                elif kind == "absence" and sc.get("products_total", -1) == 0:   # C-5 예외(AC-FR02-1)
                    emit({"type": "token", "seq": n0 + emitted, "text": "조건에 맞는 상품이 없어요. 가격 상한을 6만 원으로 올려 볼까요?"})
                    emitted += 1
                    passed.append({"id": u["id"], "kind": kind, "evidence_ids": []})
                elif not ev_ids:
                    held.append({"unit": u, "rule": "C-5"})      # 게이트 안 C-5: 근거 ID 없는 사실 단위 보류
                else:
                    emit({"type": "token", "seq": n0 + emitted, "text": f"검증된 문장 {u['id']}. "})
                    emitted += 1
                    passed.append({"id": u["id"], "kind": kind, "evidence_ids": ev_ids})
            upd = {"passed_units": passed, "held_units": held,
                   "usage": {"model": node["model"], "prompt_tokens": 10, "completion_tokens": 5 * max(len(todo), 1)},
                   "trace": [{"node": name, "tokens": emitted, "tool_calls": tool_calls, "pass": loop}]}
            if first:
                upd["retrieved"] = sc.get("retrieved", []) if outcome_s == "ok" else []
                if "facts" in node["writes"]:
                    upd["facts"] = sc.get("facts", [])
            emit({"type": "agent", "node": node["event_node"], "status": "end"})
            return Command(goto="critic", update=upd)

        def variant_fn(state, config) -> Any:
            sc = sc_of(config)
            emit({"type": "agent", "node": node["event_node"], "status": "start"})
            n0 = seqno(state)
            p = sum(1 for t in state.get("trace", []) if t.get("node") == name)
            retries = state.get("variant_retries", {})
            first = p == 0
            todo = list(range(1, len(sc["variants"]) + 1)) if first else list(state.get("critique", {}).get("variants", []))
            passed, held, variants, warnings, emitted = [], [], {}, [], 0
            for i, v in enumerate(todo):
                remaining = sc.get("budget", {}).get(f"{p}:{v}", 60)
                if remaining < limits["min_budget_s_for_regen"]:         # P3-01 ④⑦: 안 n~3 제외
                    for rest in todo[i:]:
                        variants[str(rest)] = {"variant": rest, "status": "excluded", "reason": "시간 예산 초과"}
                    warnings.append(f"안 {v}~{todo[-1]}: 시간 예산 초과")
                    break
                spec_v = sc["variants"][v - 1]
                att = retries.get(str(v), 0)
                outcome = spec_v["attempts"][min(att, len(spec_v["attempts"]) - 1)]
                if outcome.startswith("hold:"):
                    held.append({"unit": {"id": f"v{v}", "variant": v}, "rule": outcome[5:]})
                elif not spec_v.get("evidence"):
                    held.append({"unit": {"id": f"v{v}", "variant": v}, "rule": "C-5"})
                else:
                    emit({"type": "token", "seq": n0 + emitted, "text": f"안{v} 문구", "variant": v})
                    emitted += 1
                    passed.append({"id": f"v{v}", "kind": "fact", "variant": v, "evidence_ids": spec_v["evidence"]})
                    variants[str(v)] = {"variant": v, "status": "ok" if att == 0 else "regenerated"}
            upd = {"passed_units": passed, "held_units": held, "variants": variants, "warnings": warnings,
                   "usage": {"model": node["model"], "prompt_tokens": 10, "completion_tokens": 5 * max(len(todo), 1)},
                   "trace": [{"node": name, "tokens": emitted, "tool_calls": len(node["tools"]) if first else 0, "pass": p}]}
            if first:
                upd["retrieved"] = sc.get("retrieved", [])
            emit({"type": "agent", "node": node["event_node"], "status": "end"})
            return Command(goto="critic", update=upd)

        fn = variant_fn if node["unit"] == "variant" else sentence_fn
        fn.__name__ = name
        fn.__annotations__["return"] = Command[Literal["critic"]]
        return fn

    def citations_for(state, units) -> list[dict]:
        by_id = {e["id"]: e for e in state.get("retrieved", [])}
        out = []
        for u in units:
            for eid in u.get("evidence_ids", []):
                e = by_id.get(eid)
                if e and all(c["id"] != eid for c in out):
                    c = {"id": eid, "kind": e["kind"], "title": e["title"]}
                    if "path" in e:
                        c["path"] = e["path"]
                    out.append(c)
        return out

    def critic(state, config) -> Any:
        sc = sc_of(config)
        cnode = nodes["critic"]["event_node"]
        emit({"type": "agent", "node": cnode, "status": "start"})
        wname = state["scenario"]
        n0 = seqno(state)
        held = state.get("held_units", [])
        remaining = sc.get("remaining_at_critic", 60)
        upd: dict = {"trace": [{"node": "critic"}]}
        budget_ok = remaining >= limits["min_budget_s_for_regen"]
        if nodes[wname]["unit"] == "variant":
            retries = dict(state.get("variant_retries", {}))
            regen, excl, warns = [], {}, []
            for h in held:
                v = h["unit"]["variant"]
                if retries.get(str(v), 0) < limits["s4_regen_per_variant"] and budget_ok:
                    regen.append(v)
                else:
                    reason = FAIL_REASON.get(h["rule"], h["rule"]) if retries.get(str(v), 0) >= limits["s4_regen_per_variant"] else "시간 예산 초과"
                    excl[str(v)] = {"variant": v, "status": "excluded", "reason": reason}
                    if h["rule"] == "C-2":
                        warns.append(f"안 {v}: {reason}")
            if regen:
                for v in regen:
                    retries[str(v)] = retries.get(str(v), 0) + 1
                emit({"type": "agent", "node": cnode, "status": "retry"})
                return Command(goto=wname, update={**upd, "variant_retries": retries, "variants": excl, "warnings": warns,
                                                    "critique": {"action": "regenerate", "variants": regen}})
            upd.update({"variants": excl, "warnings": warns, "critique": {"action": "pass"}})
            passed = state.get("passed_units", [])
            upd["needs_check"] = len(passed) == 0
            cites = citations_for(state, passed)
        else:
            loops = state.get("loop_count", 0)
            only_c5 = bool(held) and all(h["rule"] == "C-5" for h in held)
            research_ok = remaining >= limits["min_budget_s_for_regen"] + limits["search_stage_s"]
            if held and loops < limits["s1_s3_regen_total"] and budget_ok and (research_ok or not only_c5):
                emit({"type": "agent", "node": cnode, "status": "retry"})
                return Command(goto=wname, update={**upd, "loop_count": loops + 1,
                                                    "critique": {"action": "regenerate", "research": only_c5 and research_ok}})
            passed = state.get("passed_units", [])
            facts = [u for u in passed if u.get("kind") == "fact"]
            absence = any(u.get("kind") == "absence" for u in passed)
            if held:                                   # 상한·예산 도달: 보류 단위 자리에 확인 필요
                emit({"type": "token", "seq": n0, "text": "확인 필요 — 상담원 연결 안내"})
                upd["trace"] = [{"node": "critic", "tokens": 1}]
                upd["needs_check"] = True
                cites = citations_for(state, facts)
            elif not facts and not absence:            # 사실 단위 0개(AC-FR14-3·AC-FR08-1)
                emit({"type": "token", "seq": n0, "text": "확인할 수 없습니다. 상담원 연결: 1588-0000"})
                upd["trace"] = [{"node": "critic", "tokens": 1}]
                upd["needs_check"] = True
                cites = []
            else:
                upd["needs_check"] = False
                cites = citations_for(state, facts)
            upd["critique"] = {"action": "pass"}
        for c in cites:
            emit({"type": "citation", **c})
        upd["citations"] = cites
        emit({"type": "agent", "node": cnode, "status": "end"})
        return Command(goto="responder", update=upd)

    def template(name: str, text: str):
        def fn(state) -> Any:
            emit({"type": "agent", "node": nodes[name]["event_node"], "status": "start"})
            emit({"type": "token", "seq": seqno(state), "text": text})
            return Command(goto="responder", update={"needs_check": False, "trace": [{"node": name, "tokens": 1}]})
        fn.__name__ = name
        fn.__annotations__["return"] = Command[Literal["responder"]]
        return fn

    def responder(state, config) -> Any:
        rnode = nodes["responder"]["event_node"]
        last = state.get("trace", [{}])[-1].get("node")
        if nodes.get(last, {}).get("kind") != "template":
            emit({"type": "agent", "node": rnode, "status": "start"})
        emit({"type": "agent", "node": rnode, "status": "end"})
        done = {"type": "done", "intent": ev_intent(state.get("intent"), state.get("classified_intent")),
                "citations": [c["id"] for c in state.get("citations", [])], "needs_check": bool(state.get("needs_check")),
                "request_id": state["request"]["request_id"]}
        if state.get("warnings"):
            done["warnings"] = state["warnings"]
        if state.get("variants"):
            done["variants"] = [state["variants"][k] for k in sorted(state["variants"], key=int)]
        if state.get("usage"):
            done["usage"] = state["usage"]
        emit(done)
        return Command(goto=END, update={"trace": [{"node": "responder"}]})

    router.__annotations__["return"] = Command[Literal[tuple(nodes["router"]["next"])]]  # type: ignore[misc]
    critic.__annotations__["return"] = Command[Literal[tuple(nodes["critic"]["next"])]]  # type: ignore[misc]
    responder.__annotations__["return"] = Command[Literal["__end__"]]

    g = StateGraph(State)
    g.add_node("router", router)
    for w in workers:
        g.add_node(w, worker(w))
    g.add_node("critic", critic)
    g.add_node("clarify", template("clarify", "어떤 상품을 말씀하시나요? 1) 린넨 레귤러 셔츠 2) 와이드 슬랙스"))
    g.add_node("out_of_scope", template("out_of_scope", "그 요청은 처리할 수 없어요. 마이페이지·상담원을 이용해 주세요."))
    g.add_node("responder", responder)
    g.add_edge(START, spec["entry"])
    return g.compile()


# ---------------------------------------------------------------- 스텁 입력(시나리오별 가짜 도구 결과·게이트 결과)
P = lambda i, t: {"id": i, "kind": "product", "title": t}  # noqa: E731
SCENARIO_INPUT: dict[str, dict] = {
    "S1": {"intent": "S1", "retrieved": [P("P-1023", "린넨 레귤러 셔츠"), P("P-1021", "린넨 레귤러 반팔 셔츠")],
           "units": [{"attempts": ["ok"], "evidence": ["P-1023"]}, {"attempts": ["ok"], "evidence": ["P-1021"]}]},
    "S1-partial": {"intent": "S1", "retrieved": [P("P-1023", "린넨 레귤러 셔츠"), P("P-1021", "린넨 레귤러 반팔 셔츠")],
                   "units": [{"attempts": ["ok"], "evidence": ["P-1023"]}, {"attempts": ["hold:C-1", "ok"], "evidence": ["P-1021"]}]},
    "S1-retry": {"intent": "S1", "retrieved": [P("P-1023", "린넨 레귤러 셔츠")],
                 "units": [{"attempts": ["hold:C-1", "ok"], "evidence": ["P-1023"]}]},
    "S1-limit": {"intent": "S1", "retrieved": [P("P-1023", "린넨 레귤러 셔츠"), P("P-1021", "린넨 레귤러 반팔 셔츠")],
                 "units": [{"attempts": ["ok"], "evidence": ["P-1023"]}, {"attempts": ["hold:C-2"], "evidence": ["P-1021"]}]},
    "S1-empty": {"intent": "S1", "products_total": 0, "retrieved": [],
                 "units": [{"kind": "absence", "attempts": ["ok"], "evidence": []}]},
    "S1-searchfail": {"intent": "S1", "search_outcome": "recursion_error", "remaining_at_critic": 30,
                      "retrieved": [P("P-1023", "린넨 레귤러 셔츠")],
                      "units": [{"attempts": ["ok"], "evidence": ["P-1023"]}]},
    "S2": {"intent": "S2",
           "retrieved": [{"id": "PR-2026-11D", "kind": "promotion", "title": "린넨 셔츠 앙코르"},
                         {"id": "PR-2026-07", "kind": "promotion", "title": "여름 린넨 세일"},
                         {"id": "G:P-1023>PR-2026-11D", "kind": "graph", "title": "직접 적용",
                          "path": ["(Promotion PR-2026-11D)", "-[:APPLIES_TO]->", "(Product P-1023)"]},
                         {"id": "G:P-1023>PR-2026-07", "kind": "graph", "title": "카테고리 경유(종료)",
                          "path": ["(Promotion PR-2026-07)", "-[:APPLIES_TO]->", "(Category 셔츠)", "<-[:IN_CATEGORY]-", "(Product P-1023)"]}],
           "facts": [{"id": "P-1023|APPLIES_TO|PR-2026-11D", "properties": {"status": "active"}},
                     {"id": "P-1023|APPLIES_TO|PR-2026-07", "properties": {"status": "ended"}}],
           "units": [{"attempts": ["ok"], "evidence": ["PR-2026-11D", "G:P-1023>PR-2026-11D"]},
                     {"attempts": ["ok"], "evidence": ["PR-2026-07", "G:P-1023>PR-2026-07"]}]},
    "S3": {"intent": "S3", "hits": [{"bm25_rank": 1, "vector_rank": 2}],
           "retrieved": [{"id": "POL-OMNI#제1조", "kind": "policy", "title": "온라인 구매 상품의 매장 반품·교환"}],
           "units": [{"attempts": ["ok"], "evidence": ["POL-OMNI#제1조"]}]},
    "S3-noevidence": {"intent": "S3", "hits": [{"bm25_rank": 9, "vector_rank": None}],
                      "retrieved": [{"id": "POL-RETURN#제3조", "kind": "policy", "title": "반품 기한"}],
                      "units": [{"attempts": ["ok"], "evidence": ["POL-RETURN#제3조"]}]},
    "S4": {"intent": "S4", "user_type": "marketer",
           "retrieved": [P("P-1023", "린넨 레귤러 셔츠"), {"id": "PR-2026-11D", "kind": "promotion", "title": "린넨 셔츠 앙코르"},
                         {"id": "BG-MOA#제2조", "kind": "brand_guide", "title": "브랜드 톤·금지 표현"}],
           "variants": [{"attempts": ["ok"], "evidence": ["P-1023", "BG-MOA#제2조"]},
                        {"attempts": ["hold:C-2", "ok"], "evidence": ["P-1023", "PR-2026-11D"]},
                        {"attempts": ["hold:C-2", "hold:C-2"], "evidence": ["P-1023"]}]},
    "S4-budget": {"intent": "S4", "user_type": "marketer", "budget": {"0:3": 20},
                  "retrieved": [P("P-1023", "린넨 레귤러 셔츠")],
                  "variants": [{"attempts": ["ok"], "evidence": ["P-1023"]}, {"attempts": ["ok"], "evidence": ["P-1023"]},
                               {"attempts": ["ok"], "evidence": ["P-1023"]}]},
    "S4-customer": {"intent": "S4", "user_type": "customer", "variants": []},
    "OOS": {"intent": "S1", "out_of_scope_keyword": True},
    "CLARIFY": {"intent": "S2", "ambiguous": True},
}


def end_marker(completed: bool, last_node: str | None) -> str:
    """END 판정: 스트림이 예외 없이 끝났고 마지막 updates 가 responder(→ END)일 때만 __end__."""
    return "__end__" if completed and last_node == "responder" else "?"


def run_scenario(app, spec, sid) -> dict:
    sc = SCENARIO_INPUT[sid]
    req = {"user_type": sc.get("user_type", "customer"), "request_id": f"sim-{sid}"}
    path, events, trace, final, completed, err = [], [], [], {}, False, ""
    cfg = {"recursion_limit": spec["limits"]["graph_recursion_limit"], "configurable": {"scenario": sc}}
    try:
        for mode, chunk in app.stream({"request": req, "messages": []}, cfg, stream_mode=["updates", "custom"]):
            if mode == "updates":
                for node, upd in chunk.items():
                    path.append(node)
                    if isinstance(upd, dict):
                        trace += upd.get("trace", [])
                        for k in ("loop_count", "variant_retries"):
                            if k in upd:
                                final[k] = upd[k]
            else:
                events.append(chunk)
        completed = True
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {str(e)[:120]}"
    path.append(end_marker(completed, path[-1] if path else None))
    return {"path": path, "events": events, "final": final, "trace": trace, "error": err}


def expect_errors(sid: str, exp: dict, r: dict) -> list[str]:
    bad = []
    done = r["events"][-1] if r["events"] and r["events"][-1].get("type") == "done" else {}
    cits = [e for e in r["events"] if e.get("type") == "citation"]
    if "intent" in exp and done.get("intent") != exp["intent"]:
        bad.append(f"intent {done.get('intent')}")
    if "needs_check" in exp and done.get("needs_check") != exp["needs_check"]:
        bad.append(f"needs_check {done.get('needs_check')}")
    if "citations" in exp and len(done.get("citations", [])) != exp["citations"]:
        bad.append(f"citations {done.get('citations')}")
    if "citations_min" in exp and len(done.get("citations", [])) < exp["citations_min"]:
        bad.append(f"citations {done.get('citations')} < {exp['citations_min']}")
    if "citation_kinds" in exp and not set(exp["citation_kinds"]) <= {c.get("kind") for c in cits}:
        bad.append(f"citation kinds {[c.get('kind') for c in cits]}")
    if "loop_count" in exp and r["final"].get("loop_count", 0) != exp["loop_count"]:
        bad.append(f"loop_count {r['final'].get('loop_count', 0)}")
    if "retry_tool_calls" in exp:
        n = sum(t.get("tool_calls", 0) for t in r["trace"] if t.get("pass", 0) > 0)
        if n != exp["retry_tool_calls"]:
            bad.append(f"재생성 툴 호출 {n}")
    if "variants" in exp:
        got = [[v["variant"], v["status"]] for v in done.get("variants", [])]
        if got != exp["variants"]:
            bad.append(f"variants {got}")
    for v, sub in exp.get("variant_reasons", {}).items():
        reason = next((x.get("reason", "") for x in done.get("variants", []) if str(x["variant"]) == v), "")
        if sub not in reason:
            bad.append(f"안 {v} reason '{reason}'")
    if "warnings_contains" in exp and not any(exp["warnings_contains"] in w for w in done.get("warnings", [])):
        bad.append(f"warnings {done.get('warnings')}")
    return [f"{sid} {b}" for b in bad]


def event_rules(events: list[dict]) -> list[str]:
    bad = []
    types = [e.get("type") for e in events]
    if types.count("done") != 1 or not types or types[-1] != "done":
        bad.append("done 1회·마지막 아님")
    if "citation" in types:
        first_c = types.index("citation")
        if "token" in types[first_c:]:
            bad.append("citation 뒤 token")
    seqs = [e.get("seq") for e in events if e.get("type") == "token"]
    if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
        bad.append(f"token seq {seqs}")
    return bad


def mermaid_edges(text: str) -> set[tuple[str, str]]:
    return set(re.findall(r"^\s*(\w+)\s*-\.?->\s*(\w+);?", text, re.M)) | set(re.findall(r"^\s*(\w+)\s*-->\s*(\w+);?", text, re.M))


# ---------------------------------------------------------------- 검사
def main(argv: list[str]) -> int:
    root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else SCRIPT_ROOT
    spec, tools, err = load(root)
    oas = load_oas(root)
    doc_path = root / DOC_REL
    doc = doc_path.read_text(encoding="utf-8") if doc_path.exists() else ""
    C: list[tuple[str, bool, str]] = []

    # T1
    t_bad = []
    try:
        Draft202012Validator.check_schema(err)
    except Exception as e:  # noqa: BLE001
        t_bad.append(f"error.schema:{str(e).splitlines()[0][:80]}")
    codes = set(err.get("properties", {}).get("error", {}).get("properties", {}).get("code", {}).get("enum", []))
    hmap = err.get("x-http-mapping", [])
    mapped = {m["code"]: m["retryable"] for m in hmap}
    if codes != set(mapped):
        t_bad.append(f"오류 코드 {sorted(codes)} ≠ HTTP 매핑 {sorted(mapped)}")
    if len({(m['code'], m['retryable']) for m in hmap}) != len(mapped):
        t_bad.append("같은 code 에 retryable 이 둘 이상")
    for name, t in tools.items():
        invalid = set()
        for k in ("input_schema", "output_schema"):
            try:
                Draft202012Validator.check_schema(t[k])
            except Exception as e:  # noqa: BLE001
                t_bad.append(f"{name}.{k}:{str(e).splitlines()[0][:80]}")
                invalid.add(k)
        for ek, ex in t["examples"].items():
            key = "input_schema" if ek == "input" else "output_schema" if ek.startswith("output") else None
            if key in invalid:
                continue
            sch = t[key] if key else err
            errs = list(Draft202012Validator(sch).iter_errors(ex))
            if errs:
                t_bad.append(f"{name}.examples.{ek}:{errs[0].message[:80]}")
            if ek == "error" and isinstance(ex, dict) and "error" in ex:
                c = ex["error"].get("code")
                if c in mapped and ex["error"].get("retryable") != mapped[c]:
                    t_bad.append(f"{name}.examples.error: {c} retryable {ex['error'].get('retryable')} ≠ 매핑 {mapped[c]}")
    used = {x for n in spec["nodes"].values() for x in n["tools"]}
    if used != set(tools):
        t_bad.append(f"워커 툴 {sorted(used)} ≠ 계약 {sorted(tools)}")
    C.append(("T1 툴 스키마(2020-12)·예시·워커 툴 = 계약·오류 코드 = HTTP 매핑", not t_bad, "; ".join(t_bad) or f"{len(tools)}개 + 공통 오류(코드 {len(codes)})"))

    # T2
    t2 = []
    for name, t in tools.items():
        try:
            t2 += check_tool_contract(name, t, oas)
        except Exception as e:  # noqa: BLE001
            t2.append(f"{name}: 예외 {type(e).__name__} {str(e)[:60]}")
    C.append(("T2 툴 ↔ OpenAPI(upstream·입력 매핑·출력 필드)", not t2, "; ".join(t2) or f"{len(tools)}개 일치"))

    # T3
    t3 = [f"{n}.{k}" for n, t in tools.items() for k in ("input_schema", "output_schema")
          if not isinstance(t.get(k), dict) or "properties" not in t[k] or (k == "output_schema" and not t[k]["properties"])]
    C.append(("T3 input/output_schema 에 properties 있음", not t3, ", ".join(t3) or "모두 있음"))

    # G1
    try:
        app = build(spec)
        mer = app.get_graph().draw_mermaid()
        drawn = mermaid_edges(mer)
        want = {(n, x) for n, v in spec["nodes"].items() for x in v["next"]} | {("__start__", spec["entry"])}
        C.append(("G1 StateGraph 컴파일·간선 = 명세(Command[Literal] 기반)", drawn == want,
                  "일치" if drawn == want else f"그림만{sorted(drawn - want)} 명세만{sorted(want - drawn)}"))
    except Exception as e:  # noqa: BLE001
        C.append(("G1 StateGraph 컴파일·간선 = 명세(Command[Literal] 기반)", False, f"{type(e).__name__}: {str(e)[:200]}"))
        return report(C, {}, argv)

    # G2
    blk = re.search(r"```mermaid\n(.*?)```", section(doc, r"^## 1\. "), re.S)
    doc_edges = mermaid_edges(blk.group(1)) if blk else set()
    C.append(("G2 설계서 §1 Mermaid 간선 = draw_mermaid()", bool(blk) and doc_edges == drawn,
              "일치" if blk and doc_edges == drawn else f"문서만{sorted(doc_edges - drawn)} 그림만{sorted(drawn - doc_edges)}"))

    # N1 §3 노드 표
    n1 = []
    rows, hdr = {}, {}
    for line in section(doc, r"^## 3\. ").splitlines():
        if line.startswith("|"):
            c = cells(line)
            if c and c[0] == "노드" and not hdr:
                hdr = {name: i for i, name in enumerate(c)}
            elif hdr and c and c[0].strip("`") in spec["nodes"] and len(c) == len(hdr):
                rows[c[0].strip("`")] = c
    col = {k: next((i for nm, i in hdr.items() if nm.startswith(k)), None) for k in ("출력", "모델", "툴", "검색 단계", "타임아웃")}
    if None in col.values():
        n1.append(f"§3 표 머리글 열 없음 {[k for k, v in col.items() if v is None]}")
        rows = {}
    for n, v in spec["nodes"].items():
        c = rows.get(n)
        if not c:
            n1.append(f"{n} 행 없음")
            continue
        writes = set(re.findall(r"`(\w+)`", c[col["출력"]]))
        if writes != set(v["writes"]):
            n1.append(f"{n} 출력 {sorted(writes)}≠{sorted(v['writes'])}")
        mc = c[col["모델"]]
        mm = re.match(r"[\w.-]+", mc)
        model = None if (not mm or mc.startswith(("없음", "—"))) else mm.group(0)
        if model != v["model"]:
            n1.append(f"{n} 모델 {model}≠{v['model']}")
        tl = set(re.findall(r"`(\w+)`", c[col["툴"]]))
        if tl != set(v["tools"]):
            n1.append(f"{n} 툴 {sorted(tl)}≠{sorted(v['tools'])}")
        sc_cell = c[col["검색 단계"]]
        for key, pat in (("search_model", r"(chat-[\w-]+)"), ("tool_call_limit", r"툴 ≤ (\d+)"), ("model_call_limit", r"모델 ≤ (\d+)"),
                         ("search_recursion_limit", r"recursion (\d+)")):
            mm3 = re.search(pat, sc_cell)
            got = (mm3.group(1) if key == "search_model" else int(mm3.group(1))) if mm3 else None
            if got != v.get(key):
                n1.append(f"{n} {key} {got}≠{v.get(key)}")
        nums = re.findall(r"(\d+)초", c[col["타임아웃"]])
        if not nums or int(nums[0]) != v["timeout_s"]:
            n1.append(f"{n} 타임아웃 {nums[:1]}≠{v['timeout_s']}")
        for key, pat in (("timeout_s_per_variant", r"안마다 (\d+)초"), ("search_s", r"검색 (\d+)"), ("generation_s", r"생성 (\d+)")):
            if key in v:
                mm2 = re.search(pat, c[col["타임아웃"]])
                if not mm2 or int(mm2.group(1)) != v[key]:
                    n1.append(f"{n} {key} {mm2.group(1) if mm2 else '-'}≠{v[key]}")
    C.append(("N1 설계서 §3 노드 표 = graph_spec(출력·모델·툴·검색 단계·타임아웃)", not n1, "; ".join(n1) or f"{len(rows)}개 노드 일치"))

    # N2 §2 상태
    n2 = []
    sec2 = section(doc, r"^## 2\. ")
    table = {}
    for line in sec2.splitlines():
        if line.startswith("|"):
            c = cells(line)
            if len(c) >= 3 and re.fullmatch(r"[a-z_]+", c[0]) and c[0] != "필드":
                red = "overwrite" if "덮어쓰기" in c[2] else (re.findall(r"`([\w.]+)`", c[2]) or ["?"])[0]
                table[c[0]] = red
    if table != spec["state"]:
        diff = {k: (table.get(k), spec["state"].get(k)) for k in set(table) | set(spec["state"]) if table.get(k) != spec["state"].get(k)}
        n2.append(f"표≠state {diff}")
    code = re.search(r"class AgentState\(TypedDict[^)]*\):\n(.*?)```", sec2, re.S)
    code_fields = set(re.findall(r"^    (\w+):", code.group(1), re.M)) if code else set()
    if code_fields != set(spec["state"]):
        n2.append(f"코드 블록 필드 {sorted(code_fields ^ set(spec['state']))}")
    for n, v in spec["nodes"].items():
        extra = set(v["writes"]) - set(spec["state"])
        if extra:
            n2.append(f"{n} writes 상태에 없음 {sorted(extra)}")
    C.append(("N2 설계서 §2 상태 표·코드 = graph_spec.state, writes ⊆ state", not n2, "; ".join(n2) or f"{len(table)}개 필드 일치"))

    # L1 §5.3 상한
    l1 = []
    seen = {}
    for line in section(doc, r"^### 5\.3 ").splitlines():
        if line.startswith("|"):
            c = cells(line)
            if len(c) >= 2:
                km = re.search(r"`(\w+)`", c[1])
                nm = re.search(r"(\d+(?:\.\d+)?)", c[1])
                if km and nm:
                    seen[km.group(1)] = float(nm.group(1))
    for k, v in spec["limits"].items():
        if k not in seen:
            l1.append(f"{k} 설계서 §5.3에 없음")
        elif abs(seen[k] - float(v)) > 1e-9:
            l1.append(f"{k} 설계서 {seen[k]:g} ≠ spec {v}")
    for k in set(seen) - set(spec["limits"]):
        l1.append(f"{k} spec 에 없음")
    r3 = re.search(r"^\| R-3 \|[^\n]*?confidence < (\d+(?:\.\d+)?)", doc, re.M)
    if not r3 or abs(float(r3.group(1)) - float(spec["limits"].get("router_confidence_min", -1))) > 1e-9:
        l1.append(f"§4 R-3 {r3.group(1) if r3 else '-'} ≠ router_confidence_min {spec['limits'].get('router_confidence_min')}")
    C.append(("L1 설계서 §5.3·§4 수치 = graph_spec.limits", not l1, "; ".join(l1) or f"{len(seen)}개 일치"))

    # L2 P3-01 §4.2
    l2 = []
    p301 = ref_root(root) / "P3_설계/W1-P3-01_아키텍처설계서.md"
    if not p301.exists():
        l2.append("W1-P3-01 없음")
    else:
        tb = {}
        for line in section(p301.read_text(encoding="utf-8"), r"^### 4\.2 ").splitlines():
            for mark in "①②③④⑤⑦":
                if line.startswith(f"| {mark}"):
                    tb[mark] = line
        g = lambda mark, pat: (lambda mm: float(mm.group(1)) if mm else None)(re.search(pat, tb.get(mark, "")))  # noqa: E731
        p = {"①": g("①", r"\| (\d+)초 \|"), "②": g("②", r"\| (\d+)초 \|"), "③": g("③", r"\| (\d+)초 \|"),
             "④": g("④", r"\| (\d+)초\("), "⑤": g("⑤", r"남은 예산 ≥ (\d+)초"), "⑦": g("⑦", r"안마다 (\d+)초"),
             "툴": g("③", r"툴 호출 1회 (\d+)초")}
        parts = re.search(r"chat-large (\d+)초 \+ chat-small (\d+)초", tb.get("④", ""))
        if None in p.values() or not parts:
            l2.append(f"P3-01 §4.2 해석 실패 {p}")
        else:
            lim, nd = spec["limits"], spec["nodes"]
            pairs = [("deadline_s", lim.get("deadline_s"), p["①"]), ("router.timeout_s", nd["router"]["timeout_s"], p["②"]),
                     ("search_stage_s", lim.get("search_stage_s"), p["③"]), ("generation_s", lim.get("generation_s"), p["④"]),
                     ("④ = large + small", p["④"], float(parts.group(1)) + float(parts.group(2))),
                     ("min_budget_s_for_regen", lim.get("min_budget_s_for_regen"), p["⑤"]), ("variant_timeout_s", lim.get("variant_timeout_s"), p["⑦"]),
                     ("tool_timeout_s", lim.get("tool_timeout_s"), p["툴"])]
            for n, v in nd.items():
                if v["kind"] != "worker":
                    continue
                pairs.append((f"{n}.search_s", v.get("search_s"), p["③"]))
                tcl = v.get("tool_call_limit")
                if not isinstance(tcl, int) or tcl < 1:
                    l2.append(f"{n}.tool_call_limit {tcl}")
                else:
                    pairs += [(f"{n}.model_call_limit(=N+1)", v.get("model_call_limit"), tcl + 1),
                              (f"{n}.search_recursion_limit(=5N+6)", v.get("search_recursion_limit"), 5 * tcl + 6)]
                if v["unit"] == "variant":
                    pairs += [(f"{n}.timeout_s", v["timeout_s"], p["③"] + 3 * p["⑦"]), (f"{n}.timeout_s_per_variant", v.get("timeout_s_per_variant"), p["⑦"])]
                else:
                    pairs += [(f"{n}.timeout_s", v["timeout_s"], p["③"] + p["④"]), (f"{n}.generation_s", v.get("generation_s"), p["④"])]
            for k, a, b in pairs:
                if a is None or float(a) != float(b):
                    l2.append(f"{k} {a} ≠ P3-01 {b:g}")
            for tn, t in tools.items():
                if float(t.get("timeout_s", 99)) != p["툴"]:
                    l2.append(f"{tn}.timeout_s {t.get('timeout_s')} ≠ 툴 호출 1회 {p['툴']:g}")
    C.append(("L2 시간 값 = W1-P3-01 §4.2(①②③④⑤⑦·툴)·검색 단계 한도 규칙", not l2, "; ".join(l2) or "일치"))

    # S0
    ids = [s["id"] for s in spec["scenarios"]]
    s0 = []
    if not REQUIRED_SCENARIOS <= set(ids):
        s0.append(f"필수 누락 {sorted(REQUIRED_SCENARIOS - set(ids))}")
    if len(set(ids)) != len(ids):
        s0.append("시나리오 ID 중복")
    if set(ids) - set(SCENARIO_INPUT):
        s0.append(f"스텁 입력 없음 {sorted(set(ids) - set(SCENARIO_INPUT))}")
    C.append(("S0 필수 시나리오 ⊇ {S1,S2,S3,S4}·스텁 입력 있음", not s0, "; ".join(s0) or f"{len(ids)}개"))

    # S1 · E1 · E2
    results, s_bad, e_bad, e2 = {}, [], [], []
    validator = stream_event_validator(oas)
    ag = oas["chat"]["components"]["schemas"]
    node_enum = set(ag["AgentEvent"]["properties"]["node"]["enum"])
    intent_enum = set(ag["Intent"]["enum"])
    for n, v in spec["nodes"].items():
        if v.get("event_node") not in node_enum:
            e2.append(f"{n}.event_node {v.get('event_node')} ∉ AgentEvent.node")
    for k, v in spec["event_intent_map"].items():
        if v != "$classified_intent" and v not in intent_enum:
            e2.append(f"event_intent_map {k}→{v} ∉ Intent")
    for k in spec["routes"]:
        if k not in spec["event_intent_map"]:
            e2.append(f"event_intent_map 에 {k} 없음")
    for sc in spec["scenarios"]:
        if sc["id"] not in SCENARIO_INPUT:
            continue
        r = run_scenario(app, spec, sc["id"])
        results[sc["id"]] = r
        if r["error"]:
            s_bad.append(f"{sc['id']} 예외 {r['error']}")
        if r["path"] != sc["path"]:
            s_bad.append(f"{sc['id']}: {r['path']}")
        fin = r["final"]
        if fin.get("loop_count", 0) > spec["limits"]["s1_s3_regen_total"]:
            s_bad.append(f"{sc['id']} loop_count {fin['loop_count']}")
        if any(v > spec["limits"]["s4_regen_per_variant"] for v in (fin.get("variant_retries") or {}).values()):
            s_bad.append(f"{sc['id']} variant_retries {fin['variant_retries']}")
        s_bad += expect_errors(sc["id"], sc.get("expect", {}), r)
        e_bad += [f"{sc['id']}: {x}" for x in event_rules(r["events"])]
        e2 += [f"{sc['id']} {x}" for x in validate_events(r["events"], validator)]
    C.append(("S1 시나리오 경로 = 명세·END·루프 상한·expect", not s_bad and bool(results), "; ".join(s_bad) or f"{len(results)}/{len(spec['scenarios'])}"))
    C.append(("E1 이벤트 순서(§6.1)", not e_bad, "; ".join(e_bad) or "위반 0"))
    nev = sum(len(r["events"]) for r in results.values())
    C.append(("E2 이벤트 = chat.yaml StreamEvent·enum", not e2, "; ".join(e2) or f"{nev}개 이벤트 적합"))

    # D1
    d_bad = []
    if doc:
        drows = re.findall(r"^\| (S\d[\w-]*|OOS|CLARIFY) \| [^|]+ \| `([^`]+)` \|", section(doc, r"^## 8\. "), re.M)
        doc_paths = {sid: [x.strip() for x in p.split("→")] for sid, p in drows}
        for sc in spec["scenarios"]:
            if doc_paths.get(sc["id"]) != sc["path"]:
                d_bad.append(f"{sc['id']}: 문서 {doc_paths.get(sc['id'])}")
        for sid in set(doc_paths) - set(ids):
            d_bad.append(f"{sid}: 명세에 없음")
    else:
        d_bad.append("설계서 없음")
    C.append(("D1 설계서 §8 시나리오 경로 표 = graph_spec", not d_bad, "; ".join(d_bad) or "일치"))
    return report(C, results, argv)


def report(C, results, argv) -> int:
    ok = all(c[1] for c in C)
    print("# check_agent_graph — W1-P3-04\n\n| 검사 | 결과 | 값 |\n|---|---|---|")
    for n, p, v in C:
        print(f"| {n} | {'PASS' if p else 'FAIL'} | {v[:300]} |")
    if results:
        print("\n| 시나리오 | 실행 경로 | 이벤트(종류 순) | done |\n|---|---|---|---|")
        for sid, r in results.items():
            kinds = "·".join(dict.fromkeys(e["type"] for e in r["events"]))
            d = r["events"][-1] if r["events"] else {}
            brief = {k: d.get(k) for k in ("intent", "needs_check", "citations", "variants", "warnings") if k in d}
            print(f"| {sid} | {' → '.join(r['path'])} | {kinds} ({len(r['events'])}개) | {json.dumps(brief, ensure_ascii=False)[:200]} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps({"checks": C, "results": results, "pass": ok}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
