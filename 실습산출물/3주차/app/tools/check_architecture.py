"""W1-P3-01 아키텍처 설계 정합성 검사.

검사 범위(뒤 단계 계약 출처: 실습자료/1주차_실습_프롬프트.md W1-P3-02·W1-P3-03·W1-P4-02~W1-P4-05)
  A. FR → 서비스: 모든 FR이 서비스 6개 중 1개 이상, 정본 FR 표 = 정본 5.2 행렬 = 설계서 §8
  B. 시퀀스 S1·S3·S4: SCG·LiteLLM 참가, 브라우저→SCG→chat-service 유입, 다른 참가자↔LiteLLM 양방향,
     반환 경로 chat-service→SCG→브라우저, 내부 서비스→브라우저 직통 금지, chat-large 생성 뒤 critic이 token보다 먼저
  C. 스트림 이벤트 6종(agent·token·reset·citation·done·error): 판별자 매핑, 이벤트별 필수 필드, type enum = 이벤트 이름
  D. 설계서 §6.1 필드·error 코드 = chat.yaml 스키마(양방향), D2 인용 종류 enum(Citation.kind ⊇ retrieval DocType ∪ {promotion, graph}, §6.1 citation kind = 스키마)
  E. 스트림 응답 content-type = text/event-stream(chat·agent)
  F. 라우팅 표: 3개 라우트, SSE 라우트 `response-timeout: -1`
  G. ADR: 4건 이상, 각각 결정·근거·기각한 대안(2행 이상)·결과 절
  H. 뒤 단계 계약: 엔드포인트·요청 필드·파라미터·enum
  I. 외부 경로 ⊂ 게이트웨이 접두사, 내부 전용 경로는 /api 아님

사용: uv run --with pyyaml app/tools/check_architecture.py [--root 산출물루트] [--json 결과파일]
종료 코드: 0 = PASS, 1 = FAIL
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

SERVICES = ["web", "api-gateway", "chat-service", "catalog-service", "agent-orchestrator", "retrieval-service"]
EVENTS = {"agent": "AgentEvent", "token": "TokenEvent", "reset": "ResetEvent",
          "citation": "CitationEvent", "done": "DoneEvent", "error": "ErrorEvent"}
REQUIRED = {
    "agent": {"type", "node", "status"},
    "token": {"type", "seq", "text"},
    "reset": {"type", "reason"},
    "citation": {"type", "id", "kind", "title"},
    "done": {"type", "intent", "citations", "needs_check", "request_id"},
    "error": {"type", "code", "message", "retryable", "request_id"},
}
INTERNAL_PARTICIPANTS = {"C", "O", "AI", "K", "R"}


class Ctx:
    def __init__(self, root: Path):
        self.root = root
        self.api = root / "P3_설계" / "api"
        self.arch = (root / "P3_설계" / "W1-P3-01_아키텍처설계서.md").read_text(encoding="utf-8")
        self.req = (root / "P2_분석" / "W1-P2-01_요구사항정본.md").read_text(encoding="utf-8")
        self._cache: dict[str, dict] = {}

    def load(self, name: str) -> dict:
        if name not in self._cache:
            self._cache[name] = yaml.safe_load((self.api / name).read_text(encoding="utf-8"))
        return self._cache[name]

    def deref(self, file: str, node):
        """$ref(같은 파일·다른 파일)를 끝까지 따라간다. allOf는 properties·required를 합친다."""
        while isinstance(node, dict) and "$ref" in node:
            ref_file, _, ptr = node["$ref"].partition("#")
            file = ref_file.lstrip("./") or file
            node = self.load(file)
            for part in ptr.strip("/").split("/"):
                node = node[part]
        if isinstance(node, dict) and "allOf" in node:
            props, req = {}, []
            for sub in node["allOf"]:
                s = self.deref(file, sub)
                props.update(s.get("properties", {}))
                req += s.get("required", [])
            return {"type": "object", "properties": props, "required": req}
        return node


def section(text: str, start: str, end: str | None) -> str:
    i = text.index(start)
    j = text.index(end, i) if end else len(text)
    return text[i:j]


def table_after(text: str, header_first: str) -> list[list[str]]:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells[0] == header_first:
            out = []
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                out.append([c.strip() for c in row.strip().strip("|").split("|")])
            return out
    return []


def svc_set(cell: str) -> set[str]:
    return {s.strip() for s in cell.replace("*", "").split(",") if s.strip()}


def check(ctx: Ctx) -> tuple[list[tuple[str, str, bool, str]], dict]:
    C: list[tuple[str, str, bool, str]] = []
    info: dict = {}
    arch, req = ctx.arch, ctx.req

    # ---- A. FR → 서비스
    fr_rows = table_after(section(req, "## 2.", "## 3."), "ID")
    fr_svc = {r[0]: svc_set(r[6]) for r in fr_rows}
    unmapped = [f for f, s in fr_svc.items() if not (s & set(SERVICES))]
    unknown = [f"{f}:{x}" for f, s in fr_svc.items() for x in s - set(SERVICES)]
    C.append(("A1 모든 FR → 서비스 ≥ 1", "20건·미매핑 0", len(fr_svc) == 20 and not unmapped, ",".join(unmapped) or f"{len(fr_svc)}건"))
    C.append(("A2 서비스 이름 유효", "0", not unknown, ",".join(unknown) or "0"))
    mat = {r[0]: {SERVICES[i] for i, v in enumerate(r[1:7]) if v} for r in table_after(section(req, "### 5.2", "## 6."), "FR")}
    d1 = [f for f in fr_svc if mat.get(f) != fr_svc[f]]
    C.append(("A3 정본 5.2 행렬 = 정본 FR 표", "차이 0", not d1, ",".join(d1) or "0"))
    am = {r[0].replace("*", ""): svc_set(r[2]) for r in table_after(section(arch, "## 8.", "## 9."), "FR")}
    d2 = [f for f in fr_svc if am.get(f) != fr_svc[f]]
    C.append(("A4 설계서 §8 = 정본 FR 표", "차이 0", not d2, ",".join(d2) or "0"))
    info["fr_services"] = {k: sorted(v) for k, v in fr_svc.items()}

    # ---- B. 시퀀스
    seq = section(arch, "## 5.", "## 6.")
    blocks = re.findall(r"### (5\.\d) ([^\n]+)\n.*?```mermaid\n(sequenceDiagram.*?)```", seq, re.S)
    seq_info, seq_fail = [], []
    for num, title, body in blocks:
        parts = dict(re.findall(r"participant (\w+) as ([^\n]+)", body))
        actors = set(re.findall(r"actor (\w+) as", body))
        gw = next((a for a, n in parts.items() if "api-gateway" in n and "SCG" in n), None)
        ai = next((a for a, n in parts.items() if "ai-gateway" in n and "LiteLLM" in n), None)
        msgs = [(m.group(1), m.group(2), m.group(3)) for m in
                re.finditer(r"^\s*(\w+)\s*-{1,2}>>\s*(\w+)\s*:\s*(.*)$", body, re.M)]
        probs = []
        if not gw or not ai:
            probs.append("참가자 없음")
        if not any(a in actors and b == gw for a, b, _ in msgs):
            probs.append("브라우저→SCG 없음")
        if not any(a == gw and b == "C" for a, b, _ in msgs):
            probs.append("SCG→chat 없음")
        if not any(b == ai and a != ai for a, b, _ in msgs):
            probs.append("X→LiteLLM 없음")
        if not any(a == ai and b != ai for a, b, _ in msgs):
            probs.append("LiteLLM→X 없음")
        if not any(a == "C" and b == gw for a, b, _ in msgs):
            probs.append("chat→SCG 반환 없음")
        if not any(a == gw and b in actors for a, b, _ in msgs):
            probs.append("SCG→브라우저 반환 없음")
        direct = [f"{a}->{b}" for a, b, _ in msgs if a in INTERNAL_PARTICIPANTS and b in actors]
        if direct:
            probs.append("내부→브라우저 직통 " + ",".join(sorted(set(direct))))
        # 게이트: chat-large 생성(재생성 포함)마다, 그 뒤 O가 보내는 첫 token 전에 critic 단계가 있어야 한다.
        # critic 단계 = orchestrator 자기 메시지(O->>O)이면서 'critic' 을 포함한 줄. agent 이벤트(critic retry)는 단계가 아니다.
        gens = [i for i, (a, b, t) in enumerate(msgs) if b == ai and "chat-large" in t]
        if not gens:
            probs.append("chat-large 생성 없음")
        for g in gens:
            tok = next((i for i, (a, b, t) in enumerate(msgs) if i > g and a == "O" and "event: token" in t), None)
            if tok is None:
                probs.append(f"생성#{g} 뒤 token 없음")
                continue
            if not any(a == "O" and b == "O" and "critic" in t for a, b, t in msgs[g + 1:tok]):
                probs.append(f"생성#{g} critic 전 token")
        seq_info.append((f"{num} {title.split(' — ')[0]}", probs, len(msgs)))
        if probs:
            seq_fail.append(f"{num}:{'/'.join(probs)}")
    C.append(("B1 시퀀스 3개(5.1 S1·5.2 S3·5.3 S4)", "3개", [b[0] for b in blocks] == ["5.1", "5.2", "5.3"], str(len(blocks))))
    C.append(("B2 시퀀스 흐름(Gateway 2종 송수신·반환 경로·직통 금지·critic 선행)", "위반 0", not seq_fail, "; ".join(seq_fail) or "0"))
    info["sequences"] = seq_info

    # ---- C. 이벤트 스키마
    chat = ctx.load("chat.yaml")
    sch = chat["components"]["schemas"]
    mapping = sch.get("StreamEvent", {}).get("discriminator", {}).get("mapping", {})
    bad_map = [e for e, s in EVENTS.items() if mapping.get(e) != f"#/components/schemas/{s}"]
    C.append(("C1 판별자 매핑 6종", "agent·token·reset·citation·done·error", not bad_map and len(mapping) == 6, ",".join(bad_map) or "OK"))
    ev_bad = []
    for e, s in EVENTS.items():
        if s not in sch:
            ev_bad.append(f"{e}:스키마없음")
            continue
        node = ctx.deref("chat.yaml", sch[s])
        props, reqd = node.get("properties", {}), set(node.get("required", []))
        miss = REQUIRED[e] - (reqd & set(props))
        if miss:
            ev_bad.append(f"{e}:필수{sorted(miss)}")
        if props.get("type", {}).get("enum") != [e]:
            ev_bad.append(f"{e}:type enum")
    C.append(("C2 이벤트별 필수 필드·type enum", "위반 0", not ev_bad, ",".join(ev_bad) or "0"))

    # ---- D. 설계서 §6.1 ↔ chat.yaml
    s61 = section(arch, "### 6.1", "**순서 규칙**")
    rows = table_after(s61, "event")
    d_bad = []
    doc_events = set()
    for r in rows:
        e = r[0].strip("`")
        doc_events.add(e)
        doc_fields = set(re.findall(r"`(\w+)`", r[2]))
        if e not in EVENTS or EVENTS[e] not in sch:
            continue
        props = set(ctx.deref("chat.yaml", sch[EVENTS[e]]).get("properties", {}))
        if doc_fields != props:
            d_bad.append(f"{e}: 문서만{sorted(doc_fields - props)} 스키마만{sorted(props - doc_fields)}")
    if doc_events != set(EVENTS):
        d_bad.append(f"이벤트 집합 {sorted(doc_events)}")
    err_row = next((r for r in rows if r[0].strip("`") == "error"), None)
    if err_row:
        doc_codes = set(re.search(r"`code`\(([^)]*)\)", err_row[2]).group(1).split("·")) if "`code`(" in err_row[2] else set()
        sch_codes = set(ctx.deref("chat.yaml", sch["ErrorEvent"])["properties"].get("code", {}).get("enum", []))
        if doc_codes != sch_codes:
            d_bad.append(f"error code 문서{sorted(doc_codes)}≠스키마{sorted(sch_codes)}")
    C.append(("D1 설계서 §6.1 이벤트·필드·error 코드 = chat.yaml(양방향)", "차이 0", not d_bad, "; ".join(d_bad) or "0"))

    # D2. 인용 종류 enum: §6.1 citation kind = chat.yaml Citation.kind ⊇ retrieval DocType(인용되는 문서 종류) ∪ {promotion, graph}
    d2 = []
    kind_enum = set(ctx.deref("chat.yaml", sch.get("Citation", {})).get("properties", {}).get("kind", {}).get("enum", []))
    doc_types = set(ctx.deref("retrieval.yaml", ctx.load("retrieval.yaml")["components"]["schemas"].get("DocType", {})).get("enum", []))
    need = doc_types | {"promotion", "graph"}
    if not need <= kind_enum:
        d2.append(f"Citation.kind 누락 {sorted(need - kind_enum)}")
    cit_row = next((r for r in rows if r[0].strip("`") == "citation"), None)
    doc_kinds = set(re.search(r"`kind`\(([^)]*)\)", cit_row[2]).group(1).split("·")) if cit_row and "`kind`(" in cit_row[2] else set()
    if doc_kinds != kind_enum:
        d2.append(f"§6.1 citation kind 문서{sorted(doc_kinds)}≠스키마{sorted(kind_enum)}")
    C.append(("D2 인용 종류: §6.1 citation kind = Citation.kind ⊇ DocType ∪ {promotion, graph}", "차이 0", not d2, "; ".join(d2) or f"{len(kind_enum)}종"))

    # ---- E. content-type
    ct_bad = []
    for f, path in (("chat.yaml", "/api/chat/stream"), ("agent.yaml", "/agent/stream")):
        content = ctx.load(f).get("paths", {}).get(path, {}).get("post", {}).get("responses", {}).get("200", {}).get("content", {})
        if list(content) != ["text/event-stream"]:
            ct_bad.append(f"{f}:{list(content)}")
    C.append(("E1 스트림 응답 = text/event-stream", "chat·agent", not ct_bad, ",".join(ct_bad) or "OK"))

    # ---- F. 라우팅
    routes = {r[0]: r for r in table_after(section(arch, "### 3.1", "### 3.2"), "라우트 ID")}
    f_bad = []
    if set(routes) != {"chat-stream", "chat", "catalog"}:
        f_bad.append(f"라우트 {sorted(routes)}")
    if "chat-stream" in routes and "response-timeout: -1" not in routes["chat-stream"][5]:
        f_bad.append("SSE 라우트 타임아웃 해제 없음")
    for rid in ("chat", "catalog"):
        if rid in routes and not re.search(r"\d+\s*초", routes[rid][5]):
            f_bad.append(f"{rid} 타임아웃 없음")
    C.append(("F1 라우팅 표·SSE 타임아웃 해제", "위반 0", not f_bad, ",".join(f_bad) or "OK"))

    # ---- G. ADR
    adrs = sorted((ctx.root / "P3_설계" / "adr").glob("ADR-*.md"))
    g_bad = []
    for p in adrs:
        t = p.read_text(encoding="utf-8")
        for h in ("## 결정", "## 근거", "## 기각한 대안", "## 결과"):
            m = re.search(rf"^{h}\s*\n(.*?)(?=^## |\Z)", t, re.M | re.S)
            if not m or len(m.group(1).strip()) < 20:
                g_bad.append(f"{p.stem}:{h[3:]}")
        alt = re.search(r"^## 기각한 대안\s*\n(.*?)(?=^## |\Z)", t, re.M | re.S)
        if alt and len([l for l in alt.group(1).splitlines() if l.startswith("|") and "---" not in l]) - 1 < 2:
            g_bad.append(f"{p.stem}:대안<2")
    C.append(("G1 ADR ≥ 4건·결정/근거/기각 대안(≥2)/결과", "위반 0", len(adrs) >= 4 and not g_bad, f"{len(adrs)}건 " + (",".join(g_bad) or "OK")))

    # ---- H. 뒤 단계 계약
    h_bad = []

    def op(f, path, method):
        o = ctx.load(f).get("paths", {}).get(path, {}).get(method)
        if not o:
            h_bad.append(f"{f}:{method.upper()} {path}")
        return o or {}

    def body_props(f, o):
        try:
            return ctx.deref(f, o["requestBody"]["content"]["application/json"]["schema"]).get("properties", {})
        except KeyError:
            return {}

    def params(o):
        return {p.get("name") for p in o.get("parameters", []) if isinstance(p, dict) and "name" in p}

    def enum_of(f, node):
        return set(ctx.deref(f, node).get("enum", [])) if node else set()

    o = op("chat.yaml", "/api/chat/stream", "post")
    bp = body_props("chat.yaml", o)
    for fld in ("message", "user_type", "channel", "tone", "length"):
        if fld not in bp:
            h_bad.append(f"ChatRequest.{fld}")
    if not {"customer", "marketer"} <= enum_of("chat.yaml", bp.get("user_type")):
        h_bad.append("ChatRequest.user_type enum")
    for fld in ("message_id", "rating"):
        if fld not in body_props("chat.yaml", op("chat.yaml", "/api/chat/feedback", "post")):
            h_bad.append(f"FeedbackRequest.{fld}")
    op("chat.yaml", "/api/chat/feedback", "get")
    op("chat.yaml", "/api/chat/conversations", "get")
    op("chat.yaml", "/api/chat/conversations/{conversationId}/messages", "get")
    if "rating" not in ctx.deref("chat.yaml", sch.get("Message", {})).get("properties", {}):
        h_bad.append("Message.rating")
    if "variant" not in ctx.deref("chat.yaml", sch.get("TokenEvent", {})).get("properties", {}):
        h_bad.append("TokenEvent.variant")
    if "variants" not in ctx.deref("chat.yaml", sch.get("DoneEvent", {})).get("properties", {}):
        h_bad.append("DoneEvent.variants")
    if not {"categoryId", "maxPrice", "material"} <= params(op("catalog.yaml", "/api/catalog/products", "get")):
        h_bad.append("products 파라미터")
    if not {"productId", "categoryId", "channel", "activeAt"} <= params(op("catalog.yaml", "/api/catalog/promotions", "get")):
        h_bad.append("promotions 파라미터")
    if "productId" not in params(op("catalog.yaml", "/api/catalog/stores", "get")):
        h_bad.append("stores productId(STOCKS)")
    op("catalog.yaml", "/api/catalog/policies", "get")
    for fld in ("query", "top_k", "filters"):
        if fld not in body_props("retrieval.yaml", op("retrieval.yaml", "/search/hybrid", "post")):
            h_bad.append(f"hybrid.{fld}")
    if "query" not in body_props("retrieval.yaml", op("retrieval.yaml", "/search/graph", "post")):
        h_bad.append("graph.query")
    op("retrieval.yaml", "/ingest/seed", "post")
    op("retrieval.yaml", "/healthz", "get")
    ab = body_props("agent.yaml", op("agent.yaml", "/agent/stream", "post"))
    for fld in ("conversation_id", "message", "user_type"):
        if fld not in ab:
            h_bad.append(f"AgentRequest.{fld}")
    if not {"customer", "marketer"} <= enum_of("agent.yaml", ab.get("user_type")):
        h_bad.append("AgentRequest.user_type enum")
    C.append(("H1 뒤 단계 계약(W1-P3-02·03, W1-P4-02~05)", "누락 0", not h_bad, ",".join(h_bad) or "OK"))

    # ---- I. 경로 노출
    ext_bad = [p for f, pre in (("chat.yaml", "/api/chat/"), ("catalog.yaml", "/api/catalog/")) for p in ctx.load(f)["paths"] if not p.startswith(pre)]
    int_bad = [p for f in ("retrieval.yaml", "agent.yaml") for p in ctx.load(f)["paths"] if p.startswith("/api")]
    C.append(("I1 외부 경로 ⊂ 게이트웨이 접두사·내부 전용은 /api 아님", "위반 0", not ext_bad and not int_bad, ",".join(ext_bad + int_bad) or "0"))
    return C, info


def main(argv: list[str]) -> int:
    root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else Path(__file__).resolve().parents[2]
    checks, info = check(Ctx(root))
    ok = all(c[2] for c in checks)
    print(f"# check_architecture — {root.name}")
    print("\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for n, c, p, v in checks:
        print(f"| {n} | {c} | {'PASS' if p else 'FAIL'} | {v[:200]} |")
    print("\n| 시퀀스 | 위반 | 메시지 수 |\n|---|---|---|")
    for t, probs, n in info.get("sequences", []):
        print(f"| {t} | {'/'.join(probs) or '없음'} | {n} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(
            {"checks": [dict(name=n, criterion=c, passed=p, value=v) for n, c, p, v in checks],
             "info": info, "pass": ok}, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
