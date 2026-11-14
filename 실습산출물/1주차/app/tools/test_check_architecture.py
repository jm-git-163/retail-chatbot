"""check_architecture.py 음성 시험 — 설계 산출물 사본을 하나씩 변조해 검사기가 FAIL 하는지 확인한다.

사용: uv run --with pyyaml app/tools/test_check_architecture.py
종료 코드: 0 = 원본 PASS + 모든 변조 FAIL, 1 = 그 외
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_architecture as ca  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ARCH = "P3_설계/W1-P3-01_아키텍처설계서.md"
REQ = "P2_분석/W1-P2-01_요구사항정본.md"
CHAT = "P3_설계/api/chat.yaml"
AGENT = "P3_설계/api/agent.yaml"


def sub(rel, old, new):
    def f(root: Path):
        p = root / rel
        t = p.read_text(encoding="utf-8")
        assert old in t, f"변조 대상 없음: {rel}: {old[:50]}"
        p.write_text(t.replace(old, new, 1), encoding="utf-8")
    return f


def in_section(rel, start, end, fn):
    def f(root: Path):
        p = root / rel
        t = p.read_text(encoding="utf-8")
        i = t.index(start)
        j = t.index(end, i)
        new = fn(t[i:j])
        assert new != t[i:j], f"변조 없음: {start}"
        p.write_text(t[:i] + new + t[j:], encoding="utf-8")
    return f


def resub(rel, pat, rep):
    def f(root: Path):
        p = root / rel
        t, n = re.subn(pat, rep, p.read_text(encoding="utf-8"), flags=re.S | re.M)
        assert n, f"변조 없음: {pat}"
        p.write_text(t, encoding="utf-8")
    return f


CASES = [
    ("N1 S3: SCG를 자기 메시지만 남기고 브라우저→chat 직행",
     [in_section(ARCH, "### 5.2", "### 5.3", lambda s: s.replace("  U->>G: POST /api/chat/stream\n  G->>C: 중계(X-Request-Id)\n",
                                                                   "  G->>G: 아무 일 없음\n  U->>C: POST /api/chat/stream\n"))]),
    ("N2 S4: LiteLLM 응답을 모두 O->>O로, AI->>AI 1줄만",
     [in_section(ARCH, "### 5.3", "## 6.", lambda s: re.sub(r"^(\s*)AI-->>(\w+):", r"\1O->>O:", re.sub(r"^(\s*)(\w+)->>AI:", r"\1\2->>\2:", s, flags=re.M), flags=re.M).replace("  loop 안 1~3", "  AI->>AI: 자기 호출\n  loop 안 1~3", 1))]),
    ("N3 TokenEvent seq·text 삭제", [sub(CHAT, "      required: [type, seq, text]\n", "      required: [type]\n")]),
    ("N4 DoneEvent needs_check·citations 필수 해제", [sub(CHAT, "      required: [type, intent, citations, needs_check, request_id]", "      required: [type, intent, request_id]")]),
    ("N5 /api/chat/stream 응답을 application/json으로", [sub(CHAT, "            text/event-stream:\n              schema:\n                type: string\n                description: SSE", "            application/json:\n              schema:\n                type: string\n                description: SSE")]),
    ("N6 SSE 라우트 타임아웃 해제 삭제", [sub(ARCH, "`metadata.response-timeout: -1`(해제) — 스트림 전체 시간은 chat-service의 종단 마감 90초가 제한", "10초")]),
    ("N7 §6.1 error 행의 code 필드 삭제", [resub(ARCH, r"`code`\(BAD_REQUEST[^)]*\), ", "")]),
    ("N8 AgentRequest.user_type을 integer로", [sub(AGENT, "        user_type:\n          $ref: './chat.yaml#/components/schemas/UserType'", "        user_type:\n          type: integer")]),
    ("N9 ADR-002 기각 대안 절 삭제", [resub("P3_설계/adr/ADR-002_HybridRAG.md", r"^## 기각한 대안.*?(?=^## 결과)", "")]),
    ("N10 TokenEvent type enum을 agent로", [sub(CHAT, "          enum: [token]", "          enum: [agent]")]),
    ("N11 §8 FR-13에서 api-gateway 제거", [sub(ARCH, "| **api-gateway**, chat-service, agent-orchestrator, web |", "| chat-service, agent-orchestrator, web |")]),
    ("N12 정본 FR-08 담당 서비스 공란", [sub(REQ, "| Must | S3 | agent-orchestrator | 업무#9; 업무시사점1; 서비스§0 |", "| Must | S3 |  | 업무#9; 업무시사점1; 서비스§0 |")]),
    ("N13 S1: critic 단계 삭제(검증 전 token)", [in_section(ARCH, "### 5.1", "### 5.2", lambda s: s.replace("      O->>O: critic 규칙 — 상품 ID ⊂ 조회 결과, 가격·소재 = 카탈로그 값\n", ""))]),
    ("N14 S3: orchestrator→브라우저 직통 이벤트", [in_section(ARCH, "### 5.2", "### 5.3", lambda s: s.replace("      O-->>C: event: token (검증된 문장)\n", "      O-->>U: event: token (검증된 문장)\n", 1))]),
    ("N15 reset 이벤트 판별자 매핑 삭제", [sub(CHAT, "          reset: '#/components/schemas/ResetEvent'\n", "")]),
    ("N16 ChatRequest.length 삭제(SCR-03 길이)", [resub(CHAT, r"^        length:\n          type: string\n          enum: \[short, medium, long\]\n          description: S4 전용[^\n]*\n", "")]),
    ("N17 피드백 조회 GET 삭제(SCR-04)", [resub(CHAT, r"^    get:\n      tags: \[feedback\]\n      operationId: listFeedback.*?(?=^    post:)", "")]),
    ("N18 §6.1 token 행에 스키마에 없는 필드 추가", [sub(ARCH, "`type`, `seq`(0부터), `text`, `variant`", "`type`, `seq`(0부터), `text`, `variant`, `confidence`")]),
    ("N19 S4: critic 단계(O->>O) 삭제, agent{critic retry} 이벤트만 남김(qc M1)",
     [in_section(ARCH, "### 5.3", "## 6.", lambda s: s.replace("    O->>O: critic 규칙 — 수치 대조, 금지 표현, 길이\n", "").replace("      O->>O: critic 재검사\n", ""))]),
    ("N20 S4: 재생성 뒤 critic 재검사만 삭제",
     [in_section(ARCH, "### 5.3", "## 6.", lambda s: s.replace("      O->>O: critic 재검사\n", ""))]),
    ("N21 Citation.kind 에서 faq 삭제(retrieval DocType faq 를 인용할 수 없음)",
     [sub(CHAT, "enum: [product, promotion, policy, faq, brand_guide, graph]", "enum: [product, promotion, policy, brand_guide, graph]")]),
    ("N22 §6.1 citation 행 kind 에서 faq 삭제(문서 ≠ 스키마)",
     [sub(ARCH, "`kind`(product·promotion·policy·faq·brand_guide·graph)", "`kind`(product·promotion·policy·brand_guide·graph)")]),
]


def run_case(mutations) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        shutil.copytree(ROOT / "P2_분석", root / "P2_분석", ignore=shutil.ignore_patterns("*.xlsx", "evidence"))
        shutil.copytree(ROOT / "P3_설계", root / "P3_설계", ignore=shutil.ignore_patterns("evidence", "screens"))
        for m in mutations:
            m(root)
        checks, _ = ca.check(ca.Ctx(root))
        fails = [n.split(" ")[0] for n, _, p, _ in checks if not p]
        return (not fails), ",".join(fails)


def main() -> int:
    ok_all = True
    print("| 사례 | 기대 | 결과 | FAIL한 검사 |\n|---|---|---|---|")
    passed, _ = run_case([])
    print(f"| 원본 | PASS | {'PASS' if passed else 'FAIL'} | |")
    ok_all &= passed
    detected = 0
    for name, muts in CASES:
        passed, fails = run_case(muts)
        print(f"| {name} | FAIL | {'FAIL' if not passed else 'PASS(미탐지)'} | {fails} |")
        detected += (not passed)
        ok_all &= (not passed)
    print(f"\n탐지 {detected}/{len(CASES)} · 종합: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
