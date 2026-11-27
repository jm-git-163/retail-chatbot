"""테스트 시나리오(W1-P5-01) 정합성 검사.

검사 항목(T1~T14)
  T1  시나리오 ID 형식 TS-{S1|S2|S3|S4|CM}-{2자리} (제목) + 본문에서 참조한 TS ID가 실제 시나리오
  T2  시나리오 ID 중복 0
  T3  필수 항목: 층 ∈ {단위, 통합, E2E}, 목적·전제·실행 단계·단계별 조작·기대 결과가 자리표시자(빈칸·—·-·TBD)가 아님, 단계 표 열 구성, 단계 번호 01부터 연속
  T4  관련 AC ≥ 1 이고 모두 정본에 존재, 관련 NFR 이 정본에 존재(형식 오류 포함)
  T5  Must AC 커버리지(ID 매핑) 100% (정본 FR 우선순위 기준). 조항 단위 부분 검증 수는 값으로 보고
  T6  §4.1 커버리지 표 = §3 에서 도출한 AC→테스트ID·조항 검증 구분, §4.2 표: 미매핑 행 = 매핑 0인 AC, 부분 검증 행 = 매핑된 AC, 사유·담당 필수
  T7  E2E ≥ 4 이고 S1~S4 각 1개 이상
  T8  E2E 단계마다 캡처 이름 {테스트ID}_{단계 2자리}_{설명}.png, ID·단계 번호 일치, 캡처 이름 중복 0
  T9  E2E 단계마다 로케이터 ≥ 1. 백틱 값은 screen_spec.json 의 testid·scope 이거나 역할 로케이터 role=<역할>[name="…"] (screen_spec 밖 testid 는 FAIL)
  T10 정본 §5.2 테스트ID 열 ↔ 시나리오 문서(그 FR의 AC를 관련 AC로 가진 시나리오) 양방향 일치
  T11 §5 NFR 표 = 정본 NFR 전체, 측정 시나리오 = 시나리오의 관련 NFR(양방향), 미매핑 행은 실행 단계·비고 필수
  T12 §0·§2·§4.1 생성 블록 = §3 에서 다시 만든 표
  T13 층 ↔ 실행 단계: 단위 → W1-P4-01~05, 통합 → W1-P5-02·W1-P7-01, E2E → W1-P8-01
  T14 정본 줄끝 = CRLF 전용(LF 단독 줄 0) — 정본의 기존 줄끝 유지

사용 (산출물 루트 실습산출물/1주차 에서):
  python app/tools/check_test_scenarios.py [--doc 시나리오.md] [--req 정본.md] [--screens screen_spec.json] [--out 결과.txt]
  python app/tools/check_test_scenarios.py --sync   # 생성 블록과 정본 §5.2 테스트ID 칸을 §3 기준으로 다시 씀(각 파일 줄끝 유지)
종료 코드: 0 = PASS, 1 = FAIL
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOC = ROOT / "P5_테스트" / "W1-P5-01_테스트시나리오.md"
DEFAULT_REQ = ROOT / "P2_분석" / "W1-P2-01_요구사항정본.md"
DEFAULT_SCREENS = ROOT / "P3_설계" / "screens" / "screen_spec.json"

GROUPS = ["S1", "S2", "S3", "S4", "CM"]
LAYERS = ["단위", "통합", "E2E"]
ID_RX = re.compile(r"^TS-(S1|S2|S3|S4|CM)-\d{2}$")
REF_RX = re.compile(r"(?<![\w-])TS-[A-Za-z0-9]+-\d+(?![\w-])")  # 캡처 이름(TS-S1-01_01_…)은 뒤에 _ 가 붙어 제외
CAPTURE_RX = re.compile(r"^(TS-(?:S1|S2|S3|S4|CM)-\d{2})_(\d{2})_([^\s/\\`]+)\.png$")
E2E_HEAD = ["단계", "조작", "data-testid", "기대 결과", "캡처"]
STEP_HEAD = ["단계", "조작", "기대 결과"]
REQUIRED_FIELDS = ["층", "목적", "전제", "관련 AC", "관련 NFR", "실행 단계"]
GEN_BLOCKS = ["SUMMARY", "INDEX", "COVERAGE"]
PLACEHOLDER_RX = re.compile(r"^\s*(|—|–|-|TBD|tbd|N/A|미정)\s*$")
ROLE_RX = re.compile(r'^role=[a-z]+(\[name="[^"]+"\])?$')
STAGE_RX = {"단위": re.compile(r"^W1-P4-0[1-5]$"), "통합": re.compile(r"^W1-P(5-02|7-01)$"), "E2E": re.compile(r"^W1-P8-01$")}
GAP_KINDS = ["미매핑", "부분 검증"]


# ---------------------------------------------------------------- 공통 파싱
def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def tables(block: str) -> list[list[list[str]]]:
    """block 안의 Markdown 표들을 [머리글, 행...] 목록으로 돌려준다(구분 행 제외)."""
    out, cur = [], []
    for line in block.split("\n"):
        if line.startswith("|"):
            row = cells(line)
            if all(re.fullmatch(r":?-{3,}:?", c) for c in row if c) and any(row):
                continue
            cur.append(row)
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def between(text: str, start_rx: str, end_rx: str | None) -> str:
    m = re.search(start_rx, text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    if end_rx:
        e = re.search(end_rx, rest, re.M)
        if e:
            rest = rest[:e.start()]
    return rest


def split_list(v: str) -> list[str]:
    v = v.strip()
    if v in ("", "—", "-"):
        return []
    return [x.strip() for x in re.split(r"[,，]", v) if x.strip()]


# ---------------------------------------------------------------- 정본
def parse_req(text: str) -> dict:
    text = text.replace("\r\n", "\n")
    fr_rows = [r for t in tables(between(text, r"^## 2\.", r"^## 3\.")) for r in t[1:] if r and r[0].startswith("FR-")]
    ac_rows = [r for t in tables(between(text, r"^## 3\.", r"^## 4\.")) for r in t[1:] if r and r[0].startswith("AC-")]
    nfr_rows = [r for t in tables(between(text, r"^## 4\.", r"^## 5\.")) for r in t[1:] if r and r[0].startswith("NFR-")]
    prio = {r[0]: r[4] for r in fr_rows}
    ac = {r[0]: {"fr": r[1], "prio": prio.get(r[1], "?")} for r in ac_rows}
    trace, trace_has_col = {}, False
    for t in tables(between(text, r"^### 5\.2", r"^## 6\.")):
        if t and t[0] and t[0][0] == "FR":
            head = t[0]
            if "테스트ID" in head:
                trace_has_col = True
                i = head.index("테스트ID")
                trace = {r[0]: split_list(r[i]) if i < len(r) else [] for r in t[1:]}
            else:
                trace = {r[0]: [] for r in t[1:]}
    return {"fr": [r[0] for r in fr_rows], "prio": prio, "ac": ac, "nfr": [r[0] for r in nfr_rows],
            "trace": trace, "trace_has_col": trace_has_col}


def screen_testids(spec: dict) -> set[str]:
    ids = set()
    for s in spec.get("screens", []):
        for c in s.get("components", []):
            if c.get("testid"):
                ids.add(c["testid"])
            if c.get("scope"):
                ids.add(c["scope"])
    return ids


# ---------------------------------------------------------------- 시나리오 문서
def parse_doc(text: str) -> dict:
    text = text.replace("\r\n", "\n")
    sec3 = between(text, r"^## 3\.", r"^## 4\.")
    scenarios = []
    parts = re.split(r"^#### ", sec3, flags=re.M)
    for part in parts[1:]:
        head, _, body = part.partition("\n")
        sid, _, title = head.strip().partition(" ")
        fields, steps, step_head = {}, [], []
        for t in tables(body):
            if t[0][:2] == ["항목", "내용"]:
                fields = {r[0]: (r[1] if len(r) > 1 else "") for r in t[1:]}
            elif t[0] and t[0][0] == "단계":
                step_head = t[0]
                steps = [dict(zip(step_head, r + [""] * (len(step_head) - len(r)))) for r in t[1:]]
        scenarios.append({"id": sid, "title": title.strip(), "fields": fields, "step_head": step_head,
                          "steps": steps, "body": body})
    cov = {}
    for t in tables(between(text, r"^### 4\.1", r"^### 4\.2")):
        if t[0] and t[0][0] == "AC ID":
            i = t[0].index("테스트ID") if "테스트ID" in t[0] else 3
            cov = {r[0]: split_list(r[i]) for r in t[1:]}
    unm = {}
    for t in tables(between(text, r"^### 4\.2", r"^## 5\.")):
        if t[0] and t[0][0] == "AC ID":
            head = t[0]
            unm = {r[0]: dict(zip(head, r + [""] * (len(head) - len(r)))) for r in t[1:]}
    nfr_tab = {}
    for t in tables(between(text, r"^## 5\.", r"^## 6\.")):
        if t[0] and t[0][0] == "NFR":
            nfr_tab = {r[0]: {"ts": split_list(r[1]), "stage": r[2] if len(r) > 2 else "",
                              "note": r[3] if len(r) > 3 else ""} for r in t[1:]}
    gen = {}
    for name in GEN_BLOCKS:
        m = re.search(rf"<!-- GEN:{name} -->\n(.*?)<!-- /GEN:{name} -->", text, re.S)
        gen[name] = m.group(1) if m else None
    return {"text": text, "scenarios": scenarios, "coverage": cov, "unmapped": unm, "nfr": nfr_tab, "gen": gen}


def acs_of(s: dict) -> list[str]:
    return split_list(s["fields"].get("관련 AC", ""))


def nfrs_of(s: dict) -> list[str]:
    return split_list(s["fields"].get("관련 NFR", ""))


def derive(doc: dict, req: dict) -> dict:
    ac_map = {a: [] for a in req["ac"]}
    fr_map = {f: [] for f in req["fr"]}
    nfr_map = {n: [] for n in req["nfr"]}
    for s in doc["scenarios"]:
        for a in acs_of(s):
            if a in ac_map and s["id"] not in ac_map[a]:
                ac_map[a].append(s["id"])
            fr = req["ac"].get(a, {}).get("fr")
            if fr in fr_map and s["id"] not in fr_map[fr]:
                fr_map[fr].append(s["id"])
        for n in nfrs_of(s):
            if n in nfr_map and s["id"] not in nfr_map[n]:
                nfr_map[n].append(s["id"])
    order = {s["id"]: i for i, s in enumerate(doc["scenarios"])}
    for m in (ac_map, fr_map, nfr_map):
        for k in m:
            m[k].sort(key=lambda x: order.get(x, 10**6))
    return {"ac": ac_map, "fr": fr_map, "nfr": nfr_map}


def group_of(sid: str) -> str:
    m = ID_RX.match(sid)
    return m.group(1) if m else "?"


# ---------------------------------------------------------------- 생성 블록
def render(doc: dict, req: dict) -> dict[str, str]:
    d = derive(doc, req)
    sc = doc["scenarios"]
    lines = ["| 층 | " + " | ".join(GROUPS) + " | 합계 |", "|---|" + "---|" * (len(GROUPS) + 1)]
    for layer in LAYERS:
        n = [sum(1 for s in sc if s["fields"].get("층") == layer and group_of(s["id"]) == g) for g in GROUPS]
        lines.append(f"| {layer} | " + " | ".join(map(str, n)) + f" | {sum(n)} |")
    tot = [sum(1 for s in sc if group_of(s["id"]) == g) for g in GROUPS]
    lines.append("| 합계 | " + " | ".join(map(str, tot)) + f" | {sum(tot)} |")
    must = [a for a, v in req["ac"].items() if v["prio"] == "Must"]
    must_cov = [a for a in must if d["ac"][a]]
    partial = [a for a, r in doc["unmapped"].items() if r.get("구분") == "부분 검증"]
    must_full = [a for a in must_cov if a not in partial]
    must_part = [a for a in must if a in partial]
    all_cov = [a for a in req["ac"] if d["ac"][a]]
    caps = sum(len(s["steps"]) for s in sc if s["fields"].get("층") == "E2E")
    pct = (100 * len(must_cov) // len(must)) if must else 0
    lines += ["", f"- Must AC: **ID 매핑 {len(must_cov)}/{len(must)} ({pct}%)** · 조항 단위 완전 {len(must_full)}/{len(must)}"
              + (f"(부분 검증 {', '.join(must_part)} — §4.2)" if must_part else "")
              + f" · 전체 AC ID 매핑 {len(all_cov)}/{len(req['ac'])}"
              f" · NFR 측정 시나리오 연결 {sum(1 for n in req['nfr'] if d['nfr'][n])}/{len(req['nfr'])}",
              f"- E2E 단계(= 캡처 파일) 합계: **{caps}** — W1-P8-01 판정 \"캡처 파일 수 = 시나리오 단계 수 합계\"의 기대값",
              "- 실행 상태: 전 시나리오 **미실행**(R-6 — 이 문서는 설계이며 PASS 는 실행 과제에서 판정)"]
    summary = "\n".join(lines) + "\n"
    idx = ["| 테스트ID | 제목 | 층 | 관련 AC | 실행 단계 |", "|---|---|---|---|---|"]
    for s in sc:
        idx.append(f"| {s['id']} | {s['title']} | {s['fields'].get('층', '')} | {', '.join(acs_of(s))} | "
                   f"{s['fields'].get('실행 단계', '')} |")
    cov = ["| AC ID | FR | 우선순위 | 테스트ID | 건수 | 조항 검증 |", "|---|---|---|---|---|---|"]
    for a, v in req["ac"].items():
        ids = d["ac"][a]
        kind = "미매핑" if not ids else ("부분 검증" if a in partial else "완전")
        cov.append(f"| {a} | {v['fr']} | {v['prio']} | {', '.join(ids) if ids else '—'} | {len(ids)} | {kind} |")
    return {"SUMMARY": summary, "INDEX": "\n".join(idx) + "\n", "COVERAGE": "\n".join(cov) + "\n"}


# ---------------------------------------------------------------- 검사
def run(doc_path: Path, req_path: Path, screens_path: Path) -> tuple[list[tuple[str, str, bool, str]], dict]:
    doc = parse_doc(doc_path.read_text(encoding="utf-8"))
    req_raw = req_path.read_bytes()
    req = parse_req(req_raw.decode("utf-8"))
    tids = screen_testids(json.loads(screens_path.read_text(encoding="utf-8")))
    sc = doc["scenarios"]
    ids = [s["id"] for s in sc]
    idset = set(ids)
    C: list[tuple[str, str, bool, str]] = []

    def add(cid, name, crit, bad):
        C.append((f"{cid} {name}", crit, not bad, ", ".join(bad[:10]) + (f" … 외 {len(bad) - 10}" if len(bad) > 10 else "") if bad else "0"))

    # T1
    bad = [i for i in ids if not ID_RX.match(i)]
    refs = set(REF_RX.findall(doc["text"]))
    bad += [f"참조 {r}" for r in sorted(refs) if r not in idset]
    add("T1", "시나리오 ID 형식·본문 참조", "위반 0", bad)
    # T2
    dup = sorted({i for i in ids if ids.count(i) > 1})
    add("T2", "시나리오 ID 중복", "0", dup)
    # T3
    bad = []
    for s in sc:
        f = s["fields"]
        miss = [k for k in REQUIRED_FIELDS if k not in f]
        empty = [k for k in ("목적", "전제", "실행 단계") if k in f and PLACEHOLDER_RX.match(f[k])]
        if miss or empty:
            bad.append(f"{s['id']}(항목 {','.join(miss + empty)})")
        if f.get("층") not in LAYERS:
            bad.append(f"{s['id']}(층 '{f.get('층')}')")
            continue
        want = E2E_HEAD if f["층"] == "E2E" else STEP_HEAD
        if s["step_head"] != want:
            bad.append(f"{s['id']}(단계 표 열 {s['step_head']})")
            continue
        if not s["steps"]:
            bad.append(f"{s['id']}(단계 0)")
        nums = [st["단계"] for st in s["steps"]]
        if nums != [f"{i:02d}" for i in range(1, len(nums) + 1)]:
            bad.append(f"{s['id']}(단계 번호 {nums})")
        bad += [f"{s['id']}#{st['단계']}(기대 결과 자리표시자)" for st in s["steps"] if PLACEHOLDER_RX.match(st["기대 결과"])]
        bad += [f"{s['id']}#{st['단계']}(조작 자리표시자)" for st in s["steps"] if PLACEHOLDER_RX.match(st["조작"])]
    add("T3", "필수 항목·층·단계 표", "위반 0", bad)
    # T4
    bad = []
    for s in sc:
        al = acs_of(s)
        if not al:
            bad.append(f"{s['id']}(관련 AC 없음)")
        bad += [f"{s['id']}:{a}" for a in al if not re.fullmatch(r"AC-FR\d{2}-\d", a) or a not in req["ac"]]
        bad += [f"{s['id']}:{n}" for n in nfrs_of(s) if not re.fullmatch(r"NFR-\d{2}", n) or n not in req["nfr"]]
    add("T4", "관련 AC·NFR 이 정본에 존재", "위반 0", bad)
    d = derive(doc, req)
    # T5
    must = [a for a, v in req["ac"].items() if v["prio"] == "Must"]
    unc = [a for a in must if not d["ac"][a]]
    part_must = [a for a in must if doc["unmapped"].get(a, {}).get("구분") == "부분 검증"]
    C.append(("T5 Must AC 커버리지(ID 매핑)", "100%", not unc and bool(must),
              f"ID 매핑 {len(must) - len(unc)}/{len(must)}" + (f" 미매핑 {', '.join(unc)}" if unc else "")
              + f" · 조항 단위 완전 {len(must) - len(unc) - len(part_must)}/{len(must)}"
              + (f"(부분 {', '.join(part_must)})" if part_must else "")))
    # T6
    bad = []
    for a in req["ac"]:
        if sorted(doc["coverage"].get(a, [])) != sorted(d["ac"][a]):
            bad.append(f"{a}(표 {doc['coverage'].get(a, '없음')} ≠ 도출 {d['ac'][a]})")
    bad += [f"{a}(정본에 없는 행)" for a in doc["coverage"] if a not in req["ac"]]
    zero = {a for a in req["ac"] if not d["ac"][a]}
    unm_rows = {a: r for a, r in doc["unmapped"].items() if r.get("구분") == "미매핑"}
    bad += [f"{a}(미매핑인데 §4.2 에 미매핑 행 없음)" for a in sorted(zero - set(unm_rows))]
    bad += [f"{a}(매핑됐는데 §4.2 에 미매핑 행)" for a in sorted(set(unm_rows) - zero)]
    for a, r in doc["unmapped"].items():
        if a not in req["ac"]:
            bad.append(f"{a}(§4.2 정본에 없는 AC)")
        if r.get("구분") not in GAP_KINDS:
            bad.append(f"{a}(§4.2 구분 '{r.get('구분')}')")
        if r.get("구분") == "부분 검증" and a in zero:
            bad.append(f"{a}(부분 검증인데 매핑 0)")
        if r.get("우선순위") != req["ac"].get(a, {}).get("prio"):
            bad.append(f"{a}(§4.2 우선순위 '{r.get('우선순위')}')")
        if PLACEHOLDER_RX.match(r.get("사유", "")) or PLACEHOLDER_RX.match(r.get("담당", "")):
            bad.append(f"{a}(§4.2 사유·담당 비어 있음)")
    add("T6", "커버리지 표·미매핑/부분 검증 표 = 도출값", "차이 0", bad)
    # T7
    e2e = [s for s in sc if s["fields"].get("층") == "E2E"]
    per = {g: sum(1 for s in e2e if group_of(s["id"]) == g) for g in ["S1", "S2", "S3", "S4"]}
    ok7 = len(e2e) >= 4 and all(per.values())
    C.append(("T7 E2E ≥ 4 · S1~S4 각 ≥ 1", "충족", ok7, f"E2E {len(e2e)} · " + " ".join(f"{g}={n}" for g, n in per.items())))
    # T8
    bad, seen = [], {}
    for s in e2e:
        for st in s["steps"]:
            raw = st.get("캡처", "").strip().strip("`").strip()
            m = CAPTURE_RX.match(raw)
            if not m:
                bad.append(f"{s['id']}#{st['단계']}(형식 '{raw}')")
                continue
            if m.group(1) != s["id"] or m.group(2) != st["단계"]:
                bad.append(f"{s['id']}#{st['단계']}(ID·단계 불일치 '{raw}')")
            if raw in seen:
                bad.append(f"{raw}(중복: {seen[raw]})")
            seen[raw] = f"{s['id']}#{st['단계']}"
    add("T8", "E2E 캡처 이름 형식·일치·중복", "위반 0", bad)
    # T9
    bad, used, roles = [], set(), set()
    for s in e2e:
        for st in s["steps"]:
            cell = st.get("data-testid", "")
            found = re.findall(r"`([^`]+)`", cell)
            leftover = re.sub(r"`[^`]+`", "", cell).replace(",", "").strip()
            if not found:
                bad.append(f"{s['id']}#{st['단계']}(testid 없음)")
            if leftover:
                bad.append(f"{s['id']}#{st['단계']}(백틱 밖 값 '{leftover}')")
            for t in found:
                if t.startswith("role="):
                    roles.add(t)
                    if not ROLE_RX.match(t):
                        bad.append(f"{s['id']}#{st['단계']}(역할 로케이터 형식 '{t}')")
                    continue
                used.add(t)
                if t not in tids:
                    bad.append(f"{s['id']}#{st['단계']}:{t}")
    add("T9", "E2E data-testid ⊂ screen_spec(testid·scope) · 역할 로케이터 형식", "위반 0", bad)
    # T10
    bad = []
    if not req["trace_has_col"]:
        bad.append("정본 §5.2 에 테스트ID 열 없음")
    else:
        for fr in req["fr"]:
            got, want = req["trace"].get(fr), d["fr"][fr]
            if got is None:
                bad.append(f"{fr}(§5.2 행 없음)")
                continue
            miss = [x for x in want if x not in got]
            extra = [x for x in got if x not in want]
            if miss:
                bad.append(f"{fr} 정본 누락 {miss}")
            if extra:
                bad.append(f"{fr} 정본에만 있음 {extra}")
            if len(set(got)) != len(got):
                bad.append(f"{fr} 정본 칸 중복")
            if not want:
                bad.append(f"{fr}(시나리오 0)")
    add("T10", "정본 추적표 테스트ID ↔ 시나리오 양방향", "차이 0", bad)
    # T11
    bad = []
    bad += [f"{n}(§5 행 없음)" for n in req["nfr"] if n not in doc["nfr"]]
    bad += [f"{n}(정본에 없는 행)" for n in doc["nfr"] if n not in req["nfr"]]
    for n, row in doc["nfr"].items():
        if n not in req["nfr"]:
            continue
        if sorted(row["ts"]) != sorted(d["nfr"][n]):
            bad.append(f"{n}(표 {row['ts']} ≠ 시나리오 관련 NFR {d['nfr'][n]})")
        bad += [f"{n}:{t}(없는 시나리오)" for t in row["ts"] if t not in idset]
        if not row["stage"].strip() or (not row["ts"] and not row["note"].strip()):
            bad.append(f"{n}(실행 단계·비고 필요)")
    add("T11", "NFR → 측정 시나리오 표", "차이 0", bad)
    # T12
    exp = render(doc, req)
    bad = [name for name in GEN_BLOCKS if doc["gen"][name] != exp[name]]
    add("T12", "생성 블록(§0·§2·§4.1) = §3 재계산", "차이 0", bad)
    # T13
    bad = []
    for s in sc:
        layer, stage = s["fields"].get("층"), s["fields"].get("실행 단계", "").strip()
        if layer in STAGE_RX and not STAGE_RX[layer].match(stage):
            bad.append(f"{s['id']}({layer}·{stage})")
    add("T13", "층 ↔ 실행 단계", "위반 0", bad)
    # T14
    n_crlf = req_raw.count(b"\r\n")
    n_lf = req_raw.count(b"\n") - n_crlf
    C.append(("T14 정본 줄끝 CRLF 유지", "LF 단독 0·CRLF > 0", n_lf == 0 and n_crlf > 0, f"CRLF {n_crlf} · LF 단독 {n_lf}"))

    stats = {
        "scenarios": len(sc),
        "by_layer": {l: sum(1 for s in sc if s["fields"].get("층") == l) for l in LAYERS},
        "by_group": {g: sum(1 for s in sc if group_of(s["id"]) == g) for g in GROUPS},
        "e2e_per_group": per, "e2e_steps": sum(len(s["steps"]) for s in e2e),
        "must": len(must), "must_covered": len(must) - len(unc),
        "ac": len(req["ac"]), "ac_covered": sum(1 for a in req["ac"] if d["ac"][a]),
        "testids_used": sorted(used), "testids_spec": len(tids), "role_locators": sorted(roles),
        "must_partial": part_must,
    }
    return C, stats


def report(C, stats, doc_path: Path) -> str:
    out = [f"# check_test_scenarios — {doc_path.name}",
           f"시나리오={stats['scenarios']} 층={stats['by_layer']} 그룹={stats['by_group']}",
           f"E2E S별={stats['e2e_per_group']} E2E 단계(캡처)={stats['e2e_steps']}",
           f"Must AC ID 매핑={stats['must_covered']}/{stats['must']} 조항 단위 완전={stats['must_covered'] - len(stats['must_partial'])}/{stats['must']}"
           f" 부분={stats['must_partial']} 전체 AC ID 매핑={stats['ac_covered']}/{stats['ac']}",
           f"사용한 data-testid {len(stats['testids_used'])}종 / screen_spec testid·scope {stats['testids_spec']}종 · 역할 로케이터 {stats['role_locators']}",
           "", "| 검사 | 기준 | 결과 | 값 |", "|---|---|---|---|"]
    for name, crit, ok, val in C:
        out.append(f"| {name} | {crit} | {'PASS' if ok else 'FAIL'} | {val} |")
    out.append("")
    out.append(f"종합: {'PASS' if all(c[2] for c in C) else 'FAIL'}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 동기화(--sync)
def _write_keep_eol(path: Path, new_text_lf: str, eol: str) -> None:
    data = new_text_lf.replace("\n", eol).encode("utf-8")
    path.write_bytes(data)


def _eol(raw: bytes) -> str:
    return "\r\n" if raw.count(b"\r\n") > (raw.count(b"\n") - raw.count(b"\r\n")) else "\n"


def sync(doc_path: Path, req_path: Path) -> None:
    raw_doc = doc_path.read_bytes()
    doc_eol = _eol(raw_doc)
    text = raw_doc.decode("utf-8").replace("\r\n", "\n")
    doc = parse_doc(text)
    raw_req = req_path.read_bytes()
    req_eol = _eol(raw_req)
    req_text = raw_req.decode("utf-8").replace("\r\n", "\n")
    req = parse_req(req_text)
    blocks = render(doc, req)
    for name, body in blocks.items():
        pat = re.compile(rf"<!-- GEN:{name} -->\n(?:.*?<!-- /GEN:{name} -->\n)?", re.S)
        if not pat.search(text):
            raise SystemExit(f"생성 표지 없음: GEN:{name}")
        text = pat.sub(lambda _m: f"<!-- GEN:{name} -->\n{body}<!-- /GEN:{name} -->\n", text, count=1)
    _write_keep_eol(doc_path, text, doc_eol)
    if not req["trace_has_col"]:
        raise SystemExit("정본 §5.2 에 테스트ID 열이 없습니다(먼저 열을 추가하세요)")
    d = derive(parse_doc(text), req)
    lines = req_text.split("\n")
    s = next(i for i, l in enumerate(lines) if l.startswith("### 5.2"))
    e = next(i for i in range(s + 1, len(lines)) if lines[i].startswith("## "))
    for i in range(s, e):
        m = re.match(r"^\| (FR-\d{2}) \|", lines[i])
        if m:
            ids = ", ".join(d["fr"].get(m.group(1), []))
            lines[i] = re.sub(r"\|[^|]*\|\s*$", f"| {ids} |", lines[i])
    _write_keep_eol(req_path, "\n".join(lines), req_eol)
    print(f"동기화: {doc_path.name}(줄끝 {doc_eol!r}), {req_path.name} §5.2 테스트ID(줄끝 {req_eol!r})")


def main(argv: list[str]) -> int:
    def opt(name, default):
        return Path(argv[argv.index(name) + 1]).resolve() if name in argv else default
    doc, req, scr = opt("--doc", DEFAULT_DOC), opt("--req", DEFAULT_REQ), opt("--screens", DEFAULT_SCREENS)
    if "--sync" in argv:
        sync(doc, req)
    C, stats = run(doc, req, scr)
    text = report(C, stats, doc)
    sys.stdout.buffer.write(text.encode("utf-8"))
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(text.encode("utf-8"))
    return 0 if all(c[2] for c in C) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
