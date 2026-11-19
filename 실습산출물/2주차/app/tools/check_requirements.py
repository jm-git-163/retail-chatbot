"""요구사항 정본(W1-P2-01) 정합성 검사.

검사 항목
  - 모든 FR에 AC가 1~3개 있는지
  - 모든 시나리오(S1~S4)가 FR 1개 이상에 매핑되는지(FR 표의 '관련 시나리오' 열 기준, 추적표와도 대조)
  - 모든 NFR에 측정 방법·목표값이 있는지
  - AC 문장의 EARS 패턴을 문장 구조로 판정하고, 정본에 적힌 패턴과 일치하는지

사용: python app/tools/check_requirements.py [정본 경로] [--json 결과파일]
종료 코드: 0 = PASS, 1 = FAIL
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

DEFAULT_DOC = Path(__file__).resolve().parents[2] / "P2_분석" / "W1-P2-01_요구사항정본.md"
SCENARIOS = ["S1", "S2", "S3", "S4"]
PATTERNS = ["Ubiquitous", "Event-driven", "State-driven", "Unwanted", "Optional"]

# EARS 문장 구조(한국어). 순서가 중요하다: Unwanted("만약 ~이면") → State("~동안,") → Event("~때,") → Optional("~경우,") → Ubiquitous.
EARS_RULES = [
    ("Unwanted", re.compile(r"^만약 .+(이면|으면|하면|면), 시스템은 .+야 한다\.$")),
    ("State-driven", re.compile(r"^.+ 동안, 시스템은 .+야 한다\.$")),
    ("Event-driven", re.compile(r"^.+ 때, 시스템은 .+야 한다\.$")),
    ("Optional", re.compile(r"^.+포함된 경우, 시스템은 .+야 한다\.$")),  # Optional = 제품 구성(기능 포함) 조건만
    ("Ubiquitous", re.compile(r"^시스템은 .+야 한다\.$")),
]
# 종결은 한국어 의무형 '~(아/어/해)야 한다.'(부정 '~하지 않아야 한다.' = shall not 포함). 그 외 종결은 비EARS로 본다.

SELFTEST = [
    ("시스템은 근거를 표시해야 한다.", "Ubiquitous"),
    ("시스템은 존재하지 않는 상품을 답변에 포함하지 않아야 한다.", "Ubiquitous"),
    ("질문이 도착할 때, 시스템은 에이전트로 보내야 한다.", "Event-driven"),
    ("고객 모드가 선택되어 있는 동안, 시스템은 S4 요청을 거절해야 한다.", "State-driven"),
    ("만약 상품이 없으면, 시스템은 없다고 답해야 한다.", "Unwanted"),
    ("마케터 모드가 선택된 경우, 시스템은 메뉴를 표시해야 한다.", "NON-EARS"),  # 실행 중 상태 → State-driven 이어야 함
    ("추천 결과를 화면에 보여 준다.", "NON-EARS"),
    ("시스템은 빠르게 응답한다.", "NON-EARS"),
    ("상품이 없으면 시스템은 없다고 답해야 한다.", "NON-EARS"),
    ("사용자는 피드백을 남길 수 있어야 한다.", "NON-EARS"),
    ("시스템은 X하지 않아도 되어야 한다.", "NON-EARS"),
    ("시스템은 적절히 처리할 수 있어야 한다.", "NON-EARS"),
    ("가끔 경우, 시스템은 뭔가 해야 한다.", "NON-EARS"),
    ("웹 배너 채널이 선택된 경우, 시스템은 30자 이내로 생성해야 한다.", "NON-EARS"),
    ("클라우드 LLM 연동 기능이 포함된 경우, 시스템은 별칭으로만 호출해야 한다.", "Optional"),
]
VAGUE_SELFTEST = [("시스템은 빠르게 응답해야 한다.", True), ("만약 오류가 나면, 시스템은 대체로 처리해야 한다.", True),
                  ("시스템은 최대 1회 다시 생성해야 한다.", False)]


# 검증할 수 없게 만드는 모호어(IREB/ISO 29148 기준 예시). 구조 판정과 별개로 검사한다.
VAGUE = ["빠르게", "신속", "적절", "적당", "충분", "대체로", "가끔", "쉽게", "편리", "원활", "효율적", "최대한",
         "가능한 한", "사용자 친화", "뭔가", "등등", "필요 시", "필요한 경우", "어느 정도"]


def vague_words(sentence: str) -> list[str]:
    return [w for w in VAGUE if w in sentence]


def classify(sentence: str) -> str:
    s = sentence.strip()
    if "않아도 되어야" in s or "수 있어야 한다" in s:
        return "NON-EARS"  # 의무가 아닌 허용·능력 표현은 검증 가능한 요구가 아니다
    for name, rx in EARS_RULES:
        if rx.match(s):
            # 앞 절이 있는 패턴인데 트리거 절 안에 다른 트리거가 섞이면 모호 → 첫 일치를 채택
            return name
    return "NON-EARS"


def section(text: str, heading_prefix: str) -> str:
    m = re.search(rf"^## {re.escape(heading_prefix)}.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def table_rows(block: str, first_col_prefix: str) -> list[list[str]]:
    rows = []
    for line in block.splitlines():
        if line.startswith(f"| {first_col_prefix}"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        bad = [(s, e, classify(s)) for s, e in SELFTEST if classify(s) != e]
        bad += [(s, f"vague={e}", str(bool(vague_words(s)))) for s, e in VAGUE_SELFTEST if bool(vague_words(s)) != e]
        for s, e, g in bad:
            print(f"SELFTEST FAIL: {s!r} expected={e} got={g}")
        n = len(SELFTEST) + len(VAGUE_SELFTEST)
        print(f"selftest {n - len(bad)}/{n} {'PASS' if not bad else 'FAIL'}")
        return 0 if not bad else 1
    json_out = None
    if "--json" in argv:
        i = argv.index("--json")
        json_out = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    args = [a for a in argv if not a.startswith("--")]
    doc = Path(args[0]) if args else DEFAULT_DOC
    text = doc.read_text(encoding="utf-8")

    fr = table_rows(section(text, "2."), "FR-")
    ac = table_rows(section(text, "3."), "AC-")
    nfr = table_rows(section(text, "4."), "NFR-")
    trace = table_rows(section(text, "5."), "S")

    checks: list[tuple[str, str, bool, str]] = []
    fr_ids = [r[0] for r in fr]
    checks.append(("FR 건수", "15~20", 15 <= len(fr) <= 20, str(len(fr))))
    checks.append(("NFR 건수", "8~10", 8 <= len(nfr) <= 10, str(len(nfr))))

    # FR 필수 열 공란
    blank_fr = [r[0] for r in fr if len(r) < 10 or any(not c for c in r[:10])]
    checks.append(("FR 필수 열 공란", "0", not blank_fr, ",".join(blank_fr) or "0"))
    bad_prio = [r[0] for r in fr if r[4] not in ("Must", "Should", "Could", "Won't")]
    checks.append(("FR 우선순위 MoSCoW", "모두 유효", not bad_prio, ",".join(bad_prio) or "OK"))

    # AC 수
    ac_by_fr = Counter(r[1] for r in ac)
    no_ac = [f for f in fr_ids if ac_by_fr[f] == 0]
    over_ac = [f for f in fr_ids if ac_by_fr[f] > 3]
    orphan_ac = [r[0] for r in ac if r[1] not in fr_ids]
    bad_ac_id = [r[0] for r in ac if not re.fullmatch(r"AC-FR\d{2}-\d", r[0]) or r[0][5:7] != r[1][3:5]]
    checks.append(("FR별 AC ≥ 1", "누락 0", not no_ac, ",".join(no_ac) or "0"))
    checks.append(("FR별 AC ≤ 3", "초과 0", not over_ac, ",".join(over_ac) or "0"))
    checks.append(("AC의 FR 참조 유효", "고아 0", not orphan_ac, ",".join(orphan_ac) or "0"))
    checks.append(("AC ID 형식 AC-FR번호-n", "불일치 0", not bad_ac_id, ",".join(bad_ac_id) or "0"))

    # EARS 판정
    judged = []
    for r in ac:
        got = classify(r[3])
        judged.append({"ac": r[0], "declared": r[2], "judged": got, "ok": got == r[2]})
    mismatch = [j["ac"] for j in judged if not j["ok"]]
    non_ears = [j["ac"] for j in judged if j["judged"] == "NON-EARS"]
    checks.append(("AC EARS 구조(정규식) 일치(선언=판정)", "불일치 0", not mismatch, ",".join(mismatch) or "0"))
    checks.append(("비EARS 문장", "0", not non_ears, ",".join(non_ears) or "0"))
    vague = [f"{r[0]}({'/'.join(vague_words(r[3]))})" for r in ac if vague_words(r[3])]
    checks.append(("AC 모호어", "0", not vague, ",".join(vague) or "0"))
    pattern_count = Counter(j["judged"] for j in judged)

    # 시나리오 매핑 (FR 표 기준 + 추적표 대조)
    sc_map = {s: [r[0] for r in fr if s in re.split(r"[,\s]+", r[5])] for s in SCENARIOS}
    unmapped = [s for s, v in sc_map.items() if not v]
    checks.append(("시나리오별 FR ≥ 1", "미매핑 0", not unmapped, ",".join(unmapped) or "0"))
    trace_map = {}
    for r in trace:
        sid = r[0].split()[0]
        if sid in SCENARIOS:
            trace_map[sid] = sorted(set(re.findall(r"FR-\d{2}", r[1] + " " + r[2])))
    trace_diff = [s for s in SCENARIOS if sorted(sc_map[s]) != trace_map.get(s)]
    checks.append(("추적표 = FR 표 시나리오 열", "차이 0", not trace_diff, ",".join(trace_diff) or "0"))

    # NFR 측정 방법
    no_measure = [r[0] for r in nfr if len(r) < 6 or len(r[4]) < 15 or not r[3]]
    checks.append(("NFR 목표값·측정 방법", "누락 0", not no_measure, ",".join(no_measure) or "0"))

    ok = all(c[2] for c in checks)
    print(f"# check_requirements — {doc.name}")
    print(f"FR={len(fr)} AC={len(ac)} NFR={len(nfr)}")
    print("\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for name, crit, passed, val in checks:
        print(f"| {name} | {crit} | {'PASS' if passed else 'FAIL'} | {val} |")
    print("\n| EARS 패턴 | 개수 |\n|---|---|")
    for p in PATTERNS + ["NON-EARS"]:
        print(f"| {p} | {pattern_count.get(p, 0)} |")
    print("\n| 시나리오 | FR 수 | FR |\n|---|---|---|")
    for s in SCENARIOS:
        print(f"| {s} | {len(sc_map[s])} | {', '.join(sc_map[s])} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")

    if json_out:
        json_out.write_text(json.dumps({
            "doc": str(doc), "fr": len(fr), "ac": len(ac), "nfr": len(nfr),
            "checks": [dict(name=n, criterion=c, passed=p, value=v) for n, c, p, v in checks],
            "ears": judged, "ears_count": dict(pattern_count), "scenario_map": sc_map, "pass": ok,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
