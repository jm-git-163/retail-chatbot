"""W1-P3-01 아키텍처 설계 정합성 검사.

검사 항목
  1. 모든 FR이 서비스 6개 중 1개 이상에 매핑되는지(정본 FR 표), 설계서 §8 표 = 정본 FR 표 = 정본 5.2 행렬
  2. 설계서 시퀀스 다이어그램 3개(S1·S3·S4)에 api-gateway(SCG)와 ai-gateway(LiteLLM)가 참가자로 있고, 각각 메시지를 주고받는지
  3. chat.yaml 에 스트림 이벤트 5종(agent·token·citation·done·error) 스키마가 있는지
  4. 뒤 단계 프롬프트(W1-P4-02~05)가 지정한 엔드포인트·요청 필드가 OpenAPI에 있는지
  5. api-gateway 외부 라우트 접두사(/api/chat, /api/catalog)와 chat·catalog OpenAPI 경로가 맞는지, 내부 전용 서비스 경로가 /api 로 시작하지 않는지

사용: uv run --with pyyaml app/tools/check_architecture.py [--json 결과파일] [--arch 설계서.md] [--req 정본.md]
종료 코드: 0 = PASS, 1 = FAIL
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ARCH = ROOT / "P3_설계" / "W1-P3-01_아키텍처설계서.md"
REQ = ROOT / "P2_분석" / "W1-P2-01_요구사항정본.md"
API = ROOT / "P3_설계" / "api"
SERVICES = ["web", "api-gateway", "chat-service", "catalog-service", "agent-orchestrator", "retrieval-service"]
EVENTS = {"agent": "AgentEvent", "token": "TokenEvent", "citation": "CitationEvent", "done": "DoneEvent", "error": "ErrorEvent"}

# 뒤 단계 프롬프트가 지정한 계약(실습자료/1주차_실습_프롬프트.md W1-P4-02·03·04)
CONTRACT = [
    ("chat.yaml", "/api/chat/stream", "post", ["message", "user_type"]),
    ("chat.yaml", "/api/chat/feedback", "post", ["message_id", "rating"]),
    ("chat.yaml", "/api/chat/conversations", "get", []),
    ("catalog.yaml", "/api/catalog/products", "get", []),
    ("catalog.yaml", "/api/catalog/promotions", "get", []),
    ("catalog.yaml", "/api/catalog/stores", "get", []),
    ("catalog.yaml", "/api/catalog/policies", "get", []),
    ("retrieval.yaml", "/search/hybrid", "post", ["query", "top_k", "filters"]),
    ("retrieval.yaml", "/search/graph", "post", ["query"]),
    ("retrieval.yaml", "/ingest/seed", "post", []),
    ("retrieval.yaml", "/healthz", "get", []),
    ("agent.yaml", "/agent/stream", "post", ["conversation_id", "message", "user_type"]),
]


def table_after(text: str, header_first: str, start: int = 0) -> list[list[str]]:
    lines = text[start:].splitlines()
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells[0] == header_first:
            rows = []
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                rows.append([c.strip() for c in row.strip().strip("|").split("|")])
            return rows
    return []


def svc_set(cell: str) -> set[str]:
    return {s.strip() for s in cell.replace("*", "").split(",") if s.strip()}


def load(name: str) -> dict:
    return yaml.safe_load((API / name).read_text(encoding="utf-8"))


def resolve(spec: dict, node: dict, base: str) -> dict:
    ref = node.get("$ref") if isinstance(node, dict) else None
    if not ref:
        return node
    file, _, ptr = ref.partition("#")
    doc = load(file.lstrip("./")) if file else spec
    for part in ptr.strip("/").split("/"):
        doc = doc[part]
    return resolve(doc if not file else load(file.lstrip("./")), doc, base)


def main(argv: list[str]) -> int:
    checks: list[tuple[str, str, bool, str]] = []
    arch_path = Path(argv[argv.index("--arch") + 1]) if "--arch" in argv else ARCH  # 음성 시험용 덮어쓰기
    req_path = Path(argv[argv.index("--req") + 1]) if "--req" in argv else REQ
    arch = arch_path.read_text(encoding="utf-8")
    req = req_path.read_text(encoding="utf-8")

    # 1. FR → 서비스
    fr_rows = table_after(req, "ID", req.index("## 2."))
    fr_svc = {r[0]: svc_set(r[6]) for r in fr_rows}
    unmapped = [f for f, s in fr_svc.items() if not (s & set(SERVICES))]
    unknown = [f"{f}:{x}" for f, s in fr_svc.items() for x in s - set(SERVICES)]
    checks.append(("모든 FR → 서비스 ≥ 1 (정본 FR 표)", f"{len(fr_svc)}건 미매핑 0", not unmapped and len(fr_svc) == 20,
                   ",".join(unmapped) or f"{len(fr_svc)}건"))
    checks.append(("서비스 이름 유효", "알 수 없는 이름 0", not unknown, ",".join(unknown) or "0"))
    mat_rows = table_after(req, "FR", req.index("### 5.2"))
    mat = {r[0]: {SERVICES[i] for i, v in enumerate(r[1:7]) if v} for r in mat_rows}
    mat_diff = [f for f in fr_svc if mat.get(f) != fr_svc[f]]
    checks.append(("정본 5.2 행렬 = 정본 FR 표", "차이 0", not mat_diff, ",".join(mat_diff) or "0"))
    arch_rows = table_after(arch, "FR", arch.index("## 8."))
    arch_map = {r[0].replace("*", ""): svc_set(r[2]) for r in arch_rows}
    arch_diff = [f for f in fr_svc if arch_map.get(f) != fr_svc[f]]
    checks.append(("설계서 §8 = 정본 FR 표", "차이 0", not arch_diff, ",".join(arch_diff) or "0"))

    # 2. 시퀀스 다이어그램
    seq_sec = arch[arch.index("## 5."):arch.index("## 6.")]
    diagrams = re.findall(r"### (5\.\d [^\n]+)\n.*?```mermaid\n(sequenceDiagram.*?)```", seq_sec, re.S)
    seq_report = []
    for title, body in diagrams:
        parts = dict(re.findall(r"participant (\w+) as ([^\n]+)", body))
        gw = next((a for a, n in parts.items() if "api-gateway" in n and "SCG" in n), None)
        ai = next((a for a, n in parts.items() if "ai-gateway" in n and "LiteLLM" in n), None)
        msgs = re.findall(r"^\s*(\w+)\s*-[->]+[>)x]?\s*(\w+)\s*:", body, re.M)
        gw_used = gw and any(gw in (a, b) for a, b in msgs)
        ai_used = ai and any(ai in (a, b) for a, b in msgs)
        seq_report.append((title.split(" — ")[0], bool(gw_used), bool(ai_used), len(msgs)))
    want = {"5.1 S1": False, "5.2 S3": False, "5.3 S4": False}
    for t, g, a, _ in seq_report:
        for k in want:
            if t.startswith(k):
                want[k] = g and a
    checks.append(("시퀀스 3개(S1·S3·S4)", "3개", len(seq_report) == 3, str(len(seq_report))))
    checks.append(("시퀀스마다 SCG·LiteLLM 참가 + 메시지 송수신", "3/3", all(want.values()),
                   ", ".join(f"{k}={'OK' if v else 'NG'}" for k, v in want.items())))

    # 3. 스트림 이벤트
    chat = load("chat.yaml")
    schemas = chat["components"]["schemas"]
    mapping = schemas.get("StreamEvent", {}).get("discriminator", {}).get("mapping", {})
    ev_bad = [e for e, s in EVENTS.items() if s not in schemas or mapping.get(e) != f"#/components/schemas/{s}"]
    checks.append(("스트림 이벤트 5종 스키마(chat.yaml)", "agent·token·citation·done·error", not ev_bad, ",".join(ev_bad) or "OK"))
    arch_events = set(re.findall(r"^\| `(\w+)` \|", arch[arch.index("## 6."):arch.index("## 7.")], re.M))
    checks.append(("설계서 §6 이벤트 = chat.yaml", "일치", arch_events == set(EVENTS), ",".join(sorted(arch_events))))

    # 4. 뒤 단계 계약
    missing = []
    for file, path, method, fields in CONTRACT:
        spec = load(file)
        op = spec.get("paths", {}).get(path, {}).get(method)
        if not op:
            missing.append(f"{file}:{method.upper()} {path}")
            continue
        if fields:
            body = resolve(spec, op["requestBody"]["content"]["application/json"]["schema"], file)
            props = set(body.get("properties", {}))
            lack = [f for f in fields if f not in props]
            if lack:
                missing.append(f"{file}:{path} 필드 {lack}")
    checks.append(("뒤 단계 프롬프트 계약(엔드포인트·필드)", f"{len(CONTRACT)}개 일치", not missing, ",".join(missing) or f"{len(CONTRACT)}개"))

    # 5. 외부/내부 경로
    ext_bad = [p for f, pre in (("chat.yaml", "/api/chat/"), ("catalog.yaml", "/api/catalog/"))
               for p in load(f)["paths"] if not p.startswith(pre)]
    int_bad = [p for f in ("retrieval.yaml", "agent.yaml") for p in load(f)["paths"] if p.startswith("/api")]
    checks.append(("외부 API 경로 ⊂ 게이트웨이 라우트 접두사", "위반 0", not ext_bad, ",".join(ext_bad) or "0"))
    checks.append(("내부 전용 API가 /api 로 노출되지 않음", "위반 0", not int_bad, ",".join(int_bad) or "0"))
    routes = re.findall(r"^\| (chat-stream|chat|catalog) \| `([^`]+)`", arch, re.M)
    checks.append(("설계서 라우팅 표 3개 라우트", "chat-stream·chat·catalog", len(routes) == 3, str(routes)))

    ok = all(c[2] for c in checks)
    print("# check_architecture — W1-P3-01")
    print("\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for name, crit, passed, val in checks:
        print(f"| {name} | {crit} | {'PASS' if passed else 'FAIL'} | {val[:150]} |")
    print("\n| 시퀀스 | api-gateway(SCG) 메시지 | ai-gateway(LiteLLM) 메시지 | 메시지 수 |\n|---|---|---|---|")
    for t, g, a, n in seq_report:
        print(f"| {t} | {'있음' if g else '없음'} | {'있음' if a else '없음'} | {n} |")
    print("\n| FR | 담당 서비스 |\n|---|---|")
    for f, s in fr_svc.items():
        print(f"| {f} | {', '.join(x for x in SERVICES if x in s)} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(
            {"checks": [dict(name=n, criterion=c, passed=p, value=v) for n, c, p, v in checks],
             "sequences": seq_report, "fr_services": {k: sorted(v) for k, v in fr_svc.items()}, "pass": ok},
            ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
