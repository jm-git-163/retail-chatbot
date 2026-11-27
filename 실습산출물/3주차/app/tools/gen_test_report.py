"""W1-P8-02 테스트 결과 보고서 생성기 — 흩어진 JUnit XML·E2E 캡처를 모아 의사결정용 보고서를 만든다.

입력
  --unit-dir         P5_테스트/results/<RUN_TS>/unit         (test-all.ps1: <서비스>--TEST-*.xml · <서비스>--pytest.xml · web--vitest.xml)
  --integration-dir  P5_테스트/results/<RUN_TS>/integration  (integration--pytest.xml)
  --e2e-dir          P8_검증/e2e/<RUN_TS>                     (junit.xml + 캡처 <테스트ID>_<단계2자리>_<설명>.png)
  --scenarios        시나리오 문서(기본 P5_테스트/W1-P5-01_테스트시나리오.md) — check_test_scenarios.parse_doc 재사용
  --req              요구사항 정본(기본 P2_분석/W1-P2-01_요구사항정본.md)    — check_test_scenarios.parse_req 재사용
  --defects          수동 결함 목록 JSON(선택) · --risks 남은 위험 Markdown(선택)
  층 폴더를 주지 않거나 폴더가 없으면 그 층은 "미실행"(0건)으로 집계하고 합격 판정에서 떨어뜨린다.

출력 (--out-dir, 기본 P8_검증)
  W1-P8-02_테스트결과보고서_<RUN_TS>.md · W1-P8-02_테스트집계_<RUN_TS>.json

지원하는 JUnit 형태(모두 testcase 단위로 센다 — 상위 testsuite 의 tests/failures 속성은 믿지 않는다)
  Gradle(JUnit5)  루트 <testsuite>, testcase name = 메서드명 또는 @DisplayName
  pytest          루트 <testsuites><testsuite name="pytest">(pytest ≥ 5.1) 또는 루트 <testsuite>(구버전), <skipped type="pytest.skip|xfail">
  Vitest          루트 <testsuites time=…> 아래 파일별 <testsuite>
  Playwright      루트 <testsuites time=…> 아래 spec 파일별 <testsuite>, testcase name = describe › test 제목
  testsuite 중첩(어떤 깊이든)·네임스페이스 태그 허용. testcase 판정 우선순위 failure > error > skipped > passed(한 testcase 는 한 상태).
  파일 소요(초) = 루트 time 속성 → 없으면 최상위 testsuite time 합 → 그것도 없으면 그 안 testcase time 합.
  # 확인 필요: 4형태의 고정 데이터는 각 도구의 공개된 JUnit 출력 형태를 본떠 만든 것이다. 이 저장소에서 실제 실행
  #   (Gradle 8·pytest·Vitest 3.0.5·Playwright 1.49.1) 결과 파일로는 아직 대조하지 않았다(클러스터 미기동). 첫 실행 때 확인.

자체 대조
  집계는 ElementTree 트리 순회로, 대조는 iterparse 스트리밍 카운터(별도 구현)로 JUnit 원본을 다시 센다.
  보고서를 쓴 뒤 다시 읽어 표시 구간(<!-- S:… -->)을 재집계 결과로 만든 기대값과 줄 단위로 비교하고, JSON 도 비교한다.
  보고서의 모든 이미지·링크 대상 파일 존재를 확인한다.

사용 (산출물 루트 실습산출물/1주차 에서)
  python app/tools/gen_test_report.py --unit-dir P5_테스트/results/<TS>/unit --integration-dir P5_테스트/results/<TS>/integration \
      --e2e-dir P8_검증/e2e/<TS> --out-dir P8_검증 [--run-ts YYMMDDhhmm] [--defects defects.json] [--risks risks.md]
  python app/tools/gen_test_report.py --verify-only P8_검증/W1-P8-02_테스트결과보고서_<TS>.md
종료 코드: 0 = 생성·자체 대조 PASS(합격 판정과 무관 — 판정은 보고서 첫 줄), 1 = 수치 불일치·깨진 링크, 2 = 입력·인자 오류
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_test_scenarios as cts  # noqa: E402  — 시나리오 문서·정본 파서 재사용(형식 변경에 같이 따라간다)

ROOT = cts.ROOT
DOC_ID = "W1-P8-02"
LAYERS = ["단위", "통합", "E2E"]
LAYER_CODE = {"단위": "U", "통합": "I", "E2E": "E"}
STATUSES = ["passed", "failed", "error", "skipped"]
RUN_TS_RX = re.compile(r"^\d{10}$")
TS_IN_NAME_RX = re.compile(r"(?i)(?<![A-Za-z0-9])TS[-_](S[1-4]|CM)[-_](\d{2})(?!\d)")
CLOSED = {"해결", "종결"}
ACCEPTED = "수용"
CRITERIA = ("합격 = 단위·통합·E2E 세 층 모두 실행(≥ 1건) + 실패·오류 0 + Must AC 검증률 100% + 미해결 결함 0. "
            "조건부 합격 = 세 층 실행 + 남은 실패·오류 testcase 와 미검증 Must AC 가 모두 상태 '수용' 결함(알려진 이슈)에 연결됨. 그 밖은 불합격")
SECTIONS = ["summary", "layers", "services", "coverage", "scenarios", "unverified", "captures", "defects", "risks"]


class InputError(Exception):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _f(v) -> float:
    try:
        return float(str(v).strip().replace(",", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def _status(kinds) -> str:
    for k in ("failure", "error", "skipped"):
        if k in kinds:
            return {"failure": "failed", "error": "error", "skipped": "skipped"}[k]
    return "passed"


# ---------------------------------------------------------------- JUnit: 집계용(트리 순회)
def parse_junit_tree(path: Path) -> dict:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise InputError(f"JUnit XML 파싱 실패: {path}: {e}") from e
    rt = _local(root.tag)
    if rt not in ("testsuites", "testsuite"):
        raise InputError(f"JUnit 루트가 testsuites/testsuite 아님({rt}): {path}")
    cases = []
    for tc in root.iter():
        if _local(tc.tag) != "testcase":
            continue
        kinds = [_local(c.tag) for c in tc]
        msg = ""
        for c in tc:
            if _local(c.tag) in ("failure", "error"):
                msg = (c.get("message") or (c.text or "")).strip()
                break
        cases.append({"name": tc.get("name", ""), "classname": tc.get("classname", ""), "status": _status(kinds),
                      "time": _f(tc.get("time")), "message": msg})

    def suite_time(s) -> float:
        if s.get("time") not in (None, ""):
            return _f(s.get("time"))
        return sum(_f(t.get("time")) for t in s.iter() if _local(t.tag) == "testcase")

    if root.get("time") not in (None, ""):
        ftime = _f(root.get("time"))
    elif rt == "testsuite":
        ftime = suite_time(root)
    else:
        ftime = sum(suite_time(s) for s in root if _local(s.tag) == "testsuite")
    return {"cases": cases, "time": ftime}


# ---------------------------------------------------------------- JUnit: 대조용(스트리밍 카운터, 별도 구현)
def recount_junit(path: Path) -> dict:
    stack: list[str] = []
    cases, cur = [], None
    root_tag, root_time = None, None
    tops: list[list] = []   # [time 속성(None 가능), testcase time 합]
    try:
        for ev, el in ET.iterparse(str(path), events=("start", "end")):
            tag = _local(el.tag)
            if ev == "start":
                stack.append(tag)
                if len(stack) == 1:
                    root_tag, root_time = tag, el.get("time")
                    if tag == "testsuite":
                        tops.append([el.get("time"), 0.0])
                elif len(stack) == 2 and root_tag == "testsuites" and tag == "testsuite":
                    tops.append([el.get("time"), 0.0])
                if tag == "testcase":
                    cur = {"name": el.get("name", ""), "classname": el.get("classname", ""), "kinds": set(),
                           "time": _f(el.get("time"))}
                elif cur is not None and len(stack) >= 2 and stack[-2] == "testcase":
                    cur["kinds"].add(tag)
            else:
                if (cur is not None and tag in ("failure", "error") and len(stack) >= 2 and stack[-2] == "testcase"
                        and "msg" not in cur):
                    cur["msg"] = (el.get("message") or (el.text or "")).strip()
                stack.pop()
                if tag == "testcase" and cur is not None:
                    if tops:
                        tops[-1][1] += cur["time"]
                    cases.append({"name": cur["name"], "classname": cur["classname"], "status": _status(cur["kinds"]),
                                  "time": cur["time"], "message": cur.get("msg", "")})
                    cur = None
    except ET.ParseError as e:
        raise InputError(f"JUnit XML 파싱 실패: {path}: {e}") from e
    if root_tag not in ("testsuites", "testsuite"):
        raise InputError(f"JUnit 루트가 testsuites/testsuite 아님({root_tag}): {path}")
    if root_time not in (None, ""):
        ftime = _f(root_time)
    else:
        ftime = sum(_f(t) if t not in (None, "") else s for t, s in tops)
    return {"cases": cases, "time": ftime}


# ---------------------------------------------------------------- 입력 수집
def service_of(layer: str, fname: str) -> str:
    stem = fname[:-4] if fname.lower().endswith(".xml") else fname
    if "--" in stem:
        return stem.split("--", 1)[0]
    return "e2e" if layer == "E2E" else stem


def collect(dirs: dict, parser) -> list[dict]:
    """층별 폴더 바로 아래 *.xml 을 읽어 파일 목록(층·서비스·testcase)을 돌려준다."""
    files = []
    for layer in LAYERS:
        d = dirs.get(layer)
        if not d or not d.is_dir():
            continue
        for p in sorted(d.glob("*.xml"), key=lambda x: x.name):
            r = parser(p)
            files.append({"layer": layer, "file": p.name, "service": service_of(layer, p.name), "time": r["time"],
                          "cases": r["cases"]})
    return files


def find_captures(e2e_dir: Path | None) -> tuple[dict, list[str]]:
    caps, dup = {}, []
    if e2e_dir and e2e_dir.is_dir():
        for p in sorted(e2e_dir.rglob("*.png"), key=lambda x: x.as_posix()):
            if p.name in caps:
                dup.append(p.name)
                continue
            caps[p.name] = p
    return caps, dup


def _counts(cases) -> dict:
    c = {s: 0 for s in STATUSES}
    for x in cases:
        c[x["status"]] += 1
    return {"total": len(cases), **c}


def tc_key(f: dict, c: dict) -> str:
    return f"{f['file']}::{c['classname']}::{c['name']}"


def auto_id(f: dict, c: dict) -> str:
    return f"AUTO-{LAYER_CODE[f['layer']]}-" + hashlib.sha1(tc_key(f, c).encode("utf-8")).hexdigest()[:6].upper()


def ts_ids(c: dict) -> list[str]:
    out = []
    for m in TS_IN_NAME_RX.finditer(c["name"] + " " + c["classname"]):
        t = f"TS-{m.group(1).upper()}-{m.group(2)}"
        if t not in out:
            out.append(t)
    return out


# ---------------------------------------------------------------- 집계
def aggregate(files: list[dict], doc: dict, req: dict, captures: dict, cap_dups: list[str], defects_in: list | None,
              risks_text: str | None, run_ts: str, inputs: dict) -> dict:
    layers = {}
    for layer in LAYERS:
        fl = [f for f in files if f["layer"] == layer]
        cs = [c for f in fl for c in f["cases"]]
        layers[layer] = {"files": len(fl), **_counts(cs), "time": round(sum(f["time"] for f in fl), 3)}
    services = []
    for layer in LAYERS:
        for svc in sorted({f["service"] for f in files if f["layer"] == layer}):
            fl = [f for f in files if f["layer"] == layer and f["service"] == svc]
            services.append({"layer": layer, "service": svc, "files": len(fl), **_counts([c for f in fl for c in f["cases"]]),
                             "time": round(sum(f["time"] for f in fl), 3)})
    file_rows = [{"layer": f["layer"], "file": f["file"], "service": f["service"], **_counts(f["cases"]),
                  "time": round(f["time"], 3)} for f in files]

    # 시나리오 ↔ testcase
    scen = {s["id"]: s for s in doc["scenarios"]}
    match: dict[str, list] = {sid: [] for sid in scen}
    unknown, mismatch = [], []
    for f in files:
        for c in f["cases"]:
            for t in ts_ids(c):
                if t not in scen:
                    unknown.append(f"{t} ← {tc_key(f, c)}")
                    continue
                match[t].append((f, c))
                sl = scen[t]["fields"].get("층")
                if sl != f["layer"]:
                    mismatch.append(f"{t}(문서 층 {sl}) ← {f['layer']} {tc_key(f, c)}")
    scen_rows, cap_rows, extra_caps = [], [], []
    expected_caps = set()
    for s in doc["scenarios"]:
        sid, layer = s["id"], s["fields"].get("층", "")
        m = match[sid]
        cnt = _counts([c for _, c in m])
        exp, found = [], 0
        if layer == "E2E":
            for st in s["steps"]:
                raw = st.get("캡처", "").strip().strip("`").strip()
                if not cts.CAPTURE_RX.match(raw):
                    continue
                expected_caps.add(raw)
                p = captures.get(raw)
                found += p is not None
                cap_rows.append({"scenario": sid, "step": st.get("단계", ""), "op": st.get("조작", ""), "name": raw,
                                 "path": p})
                exp.append(raw)
        if cnt["failed"] or cnt["error"]:
            status = "실패"
        elif cnt["passed"] == 0:
            status = "결과 없음" + ("(캡처만 있음)" if found else "") + ("(건너뜀)" if cnt["skipped"] else "")
        elif layer == "E2E" and found < len(exp):
            status = "실패(캡처 누락)"
        else:
            status = "통과"
        scen_rows.append({"id": sid, "layer": layer, "acs": cts.acs_of(s), **cnt, "captures_expected": len(exp),
                          "captures_found": found, "status": status})
    extra_caps = sorted(n for n in captures if n not in expected_caps)

    # AC 커버리지
    st_of = {r["id"]: r["status"] for r in scen_rows}
    d = cts.derive(doc, req)
    partial = sorted(a for a, r in doc["unmapped"].items() if r.get("구분") == "부분 검증")
    ac_rows = []
    for a, v in req["ac"].items():
        ids = d["ac"].get(a, [])
        sts = [st_of[i] for i in ids]
        if not ids:
            ok, reason = False, "시나리오 없음"
        elif any(x.startswith("실패") for x in sts):
            ok, reason = False, "실패"
        elif "통과" not in sts:
            ok, reason = False, "시나리오는 있으나 실행 결과 없음"
        else:
            ok, reason = True, ""
        ac_rows.append({"ac": a, "fr": v["fr"], "prio": v["prio"], "scenarios": ids, "verified": ok, "reason": reason,
                        "partial": a in partial})
    must = [r for r in ac_rows if r["prio"] == "Must"]
    mv = sum(r["verified"] for r in must)
    cov = {"must_total": len(must), "must_verified": mv,
           "must_full": sum(1 for r in must if r["verified"] and not r["partial"]),
           "must_pct": round(100 * mv / len(must), 1) if must else 0.0,
           "ac_total": len(ac_rows), "ac_verified": sum(r["verified"] for r in ac_rows),
           "unverified": [{k: r[k] for k in ("ac", "fr", "prio", "reason", "scenarios")} for r in ac_rows if not r["verified"]],
           "partial": partial, "unknown_ts": unknown, "layer_mismatch": mismatch}

    # 결함: 실패·오류 testcase 초안 + 수동 병합
    defects = []
    for f in files:
        for c in f["cases"]:
            if c["status"] not in ("failed", "error"):
                continue
            msg = (c.get("message") or "").splitlines()[0][:120] if c.get("message") else ""
            defects.append({"id": auto_id(f, c), "testcase": tc_key(f, c), "source": "자동",
                            "증상": f"[{f['layer']}·{f['service']}] {c['classname']} › {c['name']}"
                                    f" — {'단언 실패' if c['status'] == 'failed' else '실행 오류'}" + (f": {msg}" if msg else ""),
                            "원인 분류": "미분류(분석 필요)", "조치": "미정", "상태": "열림", "ac": []})
    for i, m in enumerate(defects_in or []):
        if not isinstance(m, dict):
            raise InputError(f"defects[{i}] 가 객체가 아님")
        tgt = next((x for x in defects if (m.get("id") and x["id"] == m["id"]) or
                    (m.get("testcase") and x["testcase"] == m["testcase"])), None)
        if tgt is None:
            if not m.get("id"):
                raise InputError(f"defects[{i}] 수동 결함에 id 가 없음(자동 결함과도 연결 안 됨)")
            tgt = {"id": m["id"], "testcase": m.get("testcase", ""), "source": "수동", "증상": "", "원인 분류": "",
                   "조치": "", "상태": "열림", "ac": []}
            defects.append(tgt)
        else:
            tgt["source"] = "자동+수동"
        for k in ("증상", "원인 분류", "조치", "상태"):
            if str(m.get(k, "")).strip():
                tgt[k] = str(m[k]).strip()
        if m.get("ac"):
            tgt["ac"] = [str(x) for x in m["ac"]]

    # 판정
    fail_cases = [d_ for d_ in defects if d_["source"] != "수동"]
    open_def = [x for x in defects if x["상태"] not in CLOSED and x["상태"] != ACCEPTED]
    not_run = [l for l in LAYERS if layers[l]["total"] == 0]
    fe = sum(layers[l]["failed"] + layers[l]["error"] for l in LAYERS)
    unv_must = [r["ac"] for r in must if not r["verified"]]
    miss_caps = sum(1 for r in cap_rows if r["path"] is None)
    accepted_ac = {a for x in defects if x["상태"] == ACCEPTED for a in x["ac"]}
    if not not_run and fe == 0 and not unv_must and not open_def:
        verdict = "합격"
    elif (not not_run and all(x["상태"] == ACCEPTED for x in fail_cases) and set(unv_must) <= accepted_ac
          and all(x["상태"] in CLOSED or x["상태"] == ACCEPTED for x in defects)):
        verdict = "조건부 합격"
    else:
        verdict = "불합격"
    unmet = []
    if not_run:
        unmet.append(f"미실행 층 {', '.join(not_run)}")
    if fe:
        unmet.append(f"실패·오류 {fe}건")
    if unv_must:
        unmet.append(f"미검증 Must AC {len(unv_must)}건")
    if open_def:
        unmet.append(f"미해결 결함 {len(open_def)}건")

    return {"doc_id": DOC_ID, "run_ts": run_ts, "inputs": inputs, "criteria": CRITERIA, "verdict": verdict,
            "unmet": unmet, "layers": layers, "services": services, "files": file_rows, "coverage": cov,
            "scenarios": scen_rows, "ac": ac_rows,
            "captures": [{"scenario": r["scenario"], "step": r["step"], "name": r["name"], "found": r["path"] is not None}
                         for r in cap_rows],
            "captures_expected": len(cap_rows), "captures_found": len(cap_rows) - miss_caps,
            "extra_captures": extra_caps, "duplicate_captures": cap_dups,
            "defects": [{k: x[k] for k in ("id", "testcase", "source", "증상", "원인 분류", "조치", "상태", "ac")} for x in defects],
            "open_defects": len(open_def), "not_run": not_run, "risks": risks_text,
            "_cap_paths": {r["name"]: r["path"] for r in cap_rows}, "_op": {r["name"]: r["op"] for r in cap_rows}}


# ---------------------------------------------------------------- 렌더
def esc(v) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ").strip()


def fnum(x: float) -> str:
    return f"{x:.3f}"


def link_of(path: Path, base: Path) -> str:
    try:
        rel = os.path.relpath(path, base)
    except ValueError as e:
        raise InputError(f"보고서 기준 상대 경로를 만들 수 없음(드라이브가 다름): {path}") from e
    return quote(Path(rel).as_posix(), safe="/._-~")


def render_sections(a: dict, base: Path) -> dict[str, str]:
    L, cov = a["layers"], a["coverage"]
    S = {}
    nums = " · ".join(f"{l} {L[l]['passed']}/{L[l]['total']} 통과(실패 {L[l]['failed']}·오류 {L[l]['error']}·건너뜀 {L[l]['skipped']})"
                      for l in LAYERS)
    unv = [u["ac"] for u in cov["unverified"] if u["prio"] == "Must"]
    S["summary"] = "\n".join([
        f"- **합격 여부: {a['verdict']}** — 기준: {a['criteria']}." + (f" 미충족: {', '.join(a['unmet'])}." if a["unmet"] else ""),
        f"- **핵심 수치:** {nums} · Must AC 검증 {cov['must_verified']}/{cov['must_total']} ({cov['must_pct']}%)"
        f" · E2E 캡처 {a['captures_found']}/{a['captures_expected']}",
        f"- **남은 이슈:** 실패·오류 testcase {sum(L[l]['failed'] + L[l]['error'] for l in LAYERS)}건"
        f" · 미검증 Must AC {len(unv)}건" + (f"({', '.join(unv[:5])}{' 외' if len(unv) > 5 else ''})" if unv else "")
        + f" · 미해결 결함 {a['open_defects']}건 · 미실행 층 {', '.join(a['not_run']) or '없음'}"
        f" · 캡처 누락 {a['captures_expected'] - a['captures_found']}건"])
    rows = ["| 층 | 파일 | 총계 | 통과 | 실패 | 오류 | 건너뜀 | 소요(s) |", "|---|---|---|---|---|---|---|---|"]
    for l in LAYERS:
        x = L[l]
        rows.append(f"| {l} | {x['files']} | {x['total']} | {x['passed']} | {x['failed']} | {x['error']} | {x['skipped']} | "
                    f"{fnum(x['time']) if x['total'] else '미실행'} |")
    tot = {k: sum(L[l][k] for l in LAYERS) for k in ("files", "total", "passed", "failed", "error", "skipped", "time")}
    rows.append(f"| 합계 | {tot['files']} | {tot['total']} | {tot['passed']} | {tot['failed']} | {tot['error']} | {tot['skipped']} | "
                f"{fnum(tot['time'])} |")
    S["layers"] = "\n".join(rows)
    rows = ["| 층 | 서비스(파일 접두) | 파일 | 총계 | 통과 | 실패 | 오류 | 건너뜀 | 소요(s) |", "|---|---|---|---|---|---|---|---|---|"]
    rows += [f"| {s['layer']} | {esc(s['service'])} | {s['files']} | {s['total']} | {s['passed']} | {s['failed']} | {s['error']} | "
             f"{s['skipped']} | {fnum(s['time'])} |" for s in a["services"]]
    if not a["services"]:
        rows.append("| — | 결과 파일 없음 | 0 | 0 | 0 | 0 | 0 | 0 | 0.000 |")
    S["services"] = "\n".join(rows)
    S["coverage"] = "\n".join([
        f"- Must AC 검증률: **{cov['must_verified']}/{cov['must_total']} ({cov['must_pct']}%)**"
        f" · 조항 단위 완전 {cov['must_full']}/{cov['must_total']}"
        + (f"(부분 검증 {', '.join(cov['partial'])} — 시나리오 문서 §4.2)" if cov["partial"] else "")
        + f" · 전체 AC 검증 {cov['ac_verified']}/{cov['ac_total']}",
        f"- 시나리오 판정: " + " · ".join(f"{k} {sum(1 for r in a['scenarios'] if r['status'].startswith(k))}"
                                     for k in ("통과", "실패", "결과 없음")) + f" / 전체 {len(a['scenarios'])}",
        f"- 매핑 경고: 문서에 없는 TS-ID {len(cov['unknown_ts'])}건 · 층 불일치 {len(cov['layer_mismatch'])}건"
        + "".join(f"\n  - {esc(w)}" for w in (cov["unknown_ts"] + cov["layer_mismatch"])[:20])])
    rows = ["| 테스트ID | 층 | 관련 AC | 매칭 testcase | 통과 | 실패 | 오류 | 건너뜀 | 캡처 | 판정 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in a["scenarios"]:
        capc = f"{r['captures_found']}/{r['captures_expected']}" if r["layer"] == "E2E" else "—"
        rows.append(f"| {r['id']} | {r['layer']} | {', '.join(r['acs'])} | {r['total']} | {r['passed']} | {r['failed']} | "
                    f"{r['error']} | {r['skipped']} | {capc} | {r['status']} |")
    S["scenarios"] = "\n".join(rows)
    rows = ["| AC ID | FR | 우선순위 | 사유 | 관련 시나리오 |", "|---|---|---|---|---|"]
    unv_rows = sorted(cov["unverified"], key=lambda u: (u["prio"] != "Must", u["ac"]))
    rows += [f"| {u['ac']} | {u['fr']} | {u['prio']} | {u['reason']} | {', '.join(u['scenarios']) or '—'} |" for u in unv_rows]
    if not unv_rows:
        rows.append("| — | — | — | 미검증 AC 없음 | — |")
    S["unverified"] = "\n".join(rows)
    out = []
    by_s: dict[str, list] = {}
    for c in a["captures"]:
        by_s.setdefault(c["scenario"], []).append(c)
    if not by_s:
        out.append("시나리오 문서에 E2E 캡처가 정의되지 않았다.")
    for sid, cs in by_s.items():
        st = next(r["status"] for r in a["scenarios"] if r["id"] == sid)
        out += [f"#### {sid} — {st} (캡처 {sum(c['found'] for c in cs)}/{len(cs)})", "",
                "| 단계 | 조작 | 캡처 이름 | 썸네일 |", "|---|---|---|---|"]
        for c in cs:
            p = a["_cap_paths"].get(c["name"])
            op = esc(a["_op"].get(c["name"], ""))
            op = op if len(op) <= 60 else op[:59] + "…"
            if p is not None:
                lk = link_of(p, base)
                thumb = f'<a href="{lk}"><img src="{lk}" width="240" alt="{c["name"]}"></a>'
            else:
                thumb = "**누락**"
            out.append(f"| {c['step']} | {op} | `{c['name']}` | {thumb} |")
        out.append("")
    out.append(f"- 문서에 없는 캡처 {len(a['extra_captures'])}건" + (": " + ", ".join(f"`{n}`" for n in a["extra_captures"][:20])
                                                                   if a["extra_captures"] else "")
               + f" · 이름 중복(첫 파일만 사용) {len(a['duplicate_captures'])}건")
    S["captures"] = "\n".join(out)
    rows = ["| ID | 증상 | 원인 분류 | 조치 | 상태 |", "|---|---|---|---|---|"]
    rows += [f"| {esc(d['id'])} | {esc(d['증상'])} | {esc(d['원인 분류'])} | {esc(d['조치'])} | {esc(d['상태'])} |" for d in a["defects"]]
    if not a["defects"]:
        rows.append("| — | 실패·오류 testcase 없음, 수동 결함 없음 | — | — | — |")
    S["defects"] = "\n".join(rows)
    S["risks"] = a["risks"].strip() if a["risks"] and a["risks"].strip() else "미기재 (`--risks` 입력 없음)"
    return S


def render_report(a: dict, base: Path, status: str) -> str:
    S = render_sections(a, base)
    inp = a["inputs"]
    def wrap(k):
        return f"<!-- S:{k} -->\n{S[k]}\n<!-- /S:{k} -->"
    lines = [
        f"# {DOC_ID} 테스트 결과 보고서 — RUN_TS {a['run_ts']}", "",
        "| 항목 | 내용 |", "|---|---|",
        f"| 문서 ID | {DOC_ID} |", "| 주차·단계 | 1주차 · P8 검증 |",
        f"| 작성일 | {dt.date.today().isoformat()} (`app/tools/gen_test_report.py` 생성) |",
        "| 입력(근거) | " + ", ".join(f"{k} `{v}`" for k, v in inp.items() if v) + " |",
        f"| 상태 | {status} |", "",
        f"<!-- gen_test_report:inputs {json.dumps({'run_ts': a['run_ts'], **inp}, ensure_ascii=False)} -->", "",
        "## 0. 요약", "", wrap("summary"), "",
        "## 1. 층별 결과", "", "> JUnit XML 의 testcase 를 하나씩 센다(상위 testsuite 속성값은 쓰지 않음). 판정 우선순위 failure > error > skipped > passed. "
        "소요 = 파일 루트 time → 최상위 testsuite time 합 → testcase time 합.", "", wrap("layers"), "",
        "### 1.1 서비스별 소계", "", wrap("services"), "",
        "## 2. 요구사항 커버리지", "", wrap("coverage"), "",
        "**매핑 규칙과 한계**", "",
        "- testcase 의 name·classname 에서 `TS-<S1~S4|CM>-<2자리>` 를 찾는다. 대소문자와 `-`/`_` 구분은 무시한다"
        "(`test_ts_s1_05_…`·`TS_CM_03` 도 인정 — 파이썬·자바 식별자에는 `-` 를 쓸 수 없어서). 한 testcase 가 여러 ID 를 가지면 모두에 연결한다.",
        "- 시나리오 판정: 연결된 testcase 중 실패·오류가 하나라도 있으면 **실패**, 통과가 0이면 **결과 없음**, E2E 는 통과여도 문서의 단계 캡처가 하나라도 없으면 **실패(캡처 누락)**.",
        "- E2E 캡처 접두(`TS-…_NN_`)는 캡처 존재 확인에만 쓴다. 캡처만 있고 JUnit 판정이 없으면 통과로 치지 않는다(결과 없음(캡처만 있음)).",
        "- AC 판정: 시나리오 문서 §3 의 관련 AC 로 AC → 시나리오를 만들고(check_test_scenarios.derive), 연결 시나리오 중 하나 이상 통과 + 실패 0 이면 검증. "
        "미검증 사유 우선순위: 시나리오 없음 → 실패 → 시나리오는 있으나 실행 결과 없음.",
        "- **한계:** TS-ID 를 이름에 넣지 않은 단위·통합 테스트는 통과해도 어느 시나리오에도 연결되지 않아 그 시나리오는 \"결과 없음\"으로 남는다(추정 매핑을 하지 않음). "
        "testcase 가 시나리오의 단계를 모두 검사했는지는 알 수 없다(ID 단위 연결). 조항 단위 부분 검증 AC 는 시나리오 문서 §4.2 값을 그대로 표시한다. "
        "LLM 출력 판정의 품질은 각 테스트의 단언에 달려 있다.", "",
        "### 2.1 시나리오별 결과", "", wrap("scenarios"), "",
        "### 2.2 미검증 AC (Must 먼저)", "", wrap("unverified"), "",
        "## 3. E2E 단계 캡처", "", "> 링크는 이 보고서 파일 기준 상대 경로이며, 생성기가 모든 링크 대상의 존재를 확인한다.", "", wrap("captures"), "",
        "## 4. 결함 목록", "", "> 실패·오류 testcase 마다 `AUTO-<층>-<해시6>` 초안을 만들고(`--defects` 의 같은 id 또는 testcase 키 `파일::classname::name` 으로 덮어씀), "
        "수동 결함을 병합한다. 상태 `해결`·`종결` = 닫힘, `수용` = 알려진 이슈(조건부 합격 판단에 사용), 그 밖은 미해결.", "", wrap("defects"), "",
        "## 5. 남은 위험", "", wrap("risks"), "",
        "## 6. 재현·자체 대조", "",
        "```", f"python app/tools/gen_test_report.py --verify-only <이 보고서 경로>", "```",
        "보고서·집계 JSON 의 수치를 JUnit 원본에서 별도 카운터로 다시 세어 비교하고, 링크 대상 존재를 확인한다(불일치·깨진 링크 → 종료 코드 1).", ""]
    return "\n".join(lines)


def json_view(a: dict) -> dict:
    return {k: v for k, v in a.items() if not k.startswith("_")}


# ---------------------------------------------------------------- 대조
LINK_RX = [re.compile(r'(?:src|href)="([^"]+)"'), re.compile(r"\]\(([^)\s]+)\)")]


def check_links(text: str, base: Path) -> list[str]:
    bad = []
    for rx in LINK_RX:
        for m in rx.finditer(text):
            t = m.group(1)
            if re.match(r"^(https?:|mailto:|#)", t):
                continue
            p = (base / unquote(t.split("#", 1)[0])).resolve()
            if not p.is_file():
                bad.append(t)
    return sorted(set(bad))


def section(text: str, k: str) -> str | None:
    m = re.search(rf"<!-- S:{k} -->\n(.*?)\n<!-- /S:{k} -->", text, re.S)
    return m.group(1) if m else None


def build(inp_abs: dict, run_ts: str, inputs_rel: dict, parser, defects_path, risks_path) -> dict:
    req = cts.parse_req(Path(inp_abs["req"]).read_bytes().decode("utf-8"))
    doc = cts.parse_doc(Path(inp_abs["scenarios"]).read_text(encoding="utf-8"))
    dirs = {"단위": inp_abs.get("unit_dir"), "통합": inp_abs.get("integration_dir"), "E2E": inp_abs.get("e2e_dir")}
    dirs = {k: (Path(v) if v else None) for k, v in dirs.items()}
    files = collect(dirs, parser)
    caps, dups = find_captures(dirs["E2E"])
    defects = None
    if defects_path:
        try:
            defects = json.loads(Path(defects_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise InputError(f"--defects 읽기 실패: {e}") from e
        if not isinstance(defects, list):
            raise InputError("--defects 는 결함 객체의 JSON 배열이어야 함")
    risks = Path(risks_path).read_text(encoding="utf-8") if risks_path else None
    return aggregate(files, doc, req, caps, dups, defects, risks, run_ts, inputs_rel)


def diff_lines(got: str, want: str) -> str:
    g, w = got.split("\n"), want.split("\n")
    for i in range(max(len(g), len(w))):
        a_ = g[i] if i < len(g) else "<없음>"
        b_ = w[i] if i < len(w) else "<없음>"
        if a_.rstrip() != b_.rstrip():
            return f"{i + 1}행: 보고서 '{a_[:140]}' ≠ 재집계 '{b_[:140]}'"
    return ""


def verify(report: Path, overrides: dict | None = None) -> tuple[bool, list[str]]:
    """보고서·JSON 을 다시 읽어 JUnit 재집계(별도 카운터)와 비교한다."""
    msgs: list[str] = []
    text = report.read_text(encoding="utf-8")
    base = report.parent
    m = re.search(r"<!-- gen_test_report:inputs (\{.*?\}) -->", text)
    if not m:
        return False, ["보고서에 입력 표지(gen_test_report:inputs)가 없음"]
    meta = json.loads(m.group(1))
    run_ts = meta.pop("run_ts")
    rel = dict(meta)
    if overrides:
        rel.update({k: v for k, v in overrides.items() if v})
    inp_abs = {k: (str((base / v).resolve()) if v else None) for k, v in rel.items()}
    a = build(inp_abs, run_ts, meta, recount_junit, inp_abs.get("defects"), inp_abs.get("risks"))
    want = render_sections(a, base)
    for k in SECTIONS:
        got = section(text, k)
        if got is None:
            msgs.append(f"구간 {k}: 보고서에 없음")
            continue
        d = diff_lines(got, want[k])
        if d:
            msgs.append(f"구간 {k}: {d}")
    bad = check_links(text, base)
    if bad:
        msgs.append(f"깨진 링크 {len(bad)}건: {', '.join(bad[:10])}")
    jp = report.with_name(report.name.replace("_테스트결과보고서_", "_테스트집계_")).with_suffix(".json")
    if not jp.is_file():
        msgs.append(f"집계 JSON 없음: {jp.name}")
    else:
        got_j = json.loads(jp.read_text(encoding="utf-8"))
        got_j.pop("generated_at", None)
        want_j = json.loads(json.dumps(json_view(a), ensure_ascii=False, default=str))
        for k in sorted(set(got_j) | set(want_j)):
            if got_j.get(k) != want_j.get(k):
                msgs.append(f"JSON '{k}' ≠ 재집계")
    return not msgs, msgs


# ---------------------------------------------------------------- CLI
def valid_run_ts(v: str) -> str:
    if not RUN_TS_RX.match(v or ""):
        raise InputError(f"RUN_TS 형식 오류(YYMMDDhhmm 10자리): {v!r}")
    try:
        dt.datetime.strptime(v, "%y%m%d%H%M")
    except ValueError as e:
        raise InputError(f"RUN_TS 날짜·시각이 유효하지 않음: {v!r}") from e
    return v


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--unit-dir")
    ap.add_argument("--integration-dir")
    ap.add_argument("--e2e-dir")
    ap.add_argument("--out-dir", default=str(ROOT / "P8_검증"))
    ap.add_argument("--run-ts")
    ap.add_argument("--scenarios", default=str(cts.DEFAULT_DOC))
    ap.add_argument("--req", default=str(cts.DEFAULT_REQ))
    ap.add_argument("--defects")
    ap.add_argument("--risks")
    ap.add_argument("--verify-only", metavar="REPORT")
    ns = ap.parse_args(argv)
    out = sys.stdout.buffer
    try:
        if ns.verify_only:
            rp = Path(ns.verify_only).resolve()
            if not rp.is_file():
                raise InputError(f"보고서 없음: {rp}")
            ok, msgs = verify(rp)
            out.write((f"verify {rp.name}: {'PASS' if ok else 'FAIL'}\n" + "".join(f"  - {x}\n" for x in msgs)).encode("utf-8"))
            return 0 if ok else 1
        run_ts = valid_run_ts(ns.run_ts) if ns.run_ts else dt.datetime.now().strftime("%y%m%d%H%M")
        out_dir = Path(ns.out_dir).resolve()
        for k in ("scenarios", "req"):
            if not Path(getattr(ns, k)).is_file():
                raise InputError(f"--{k} 파일 없음: {getattr(ns, k)}")
        for k in ("unit_dir", "integration_dir", "e2e_dir"):
            v = getattr(ns, k)
            if v and not Path(v).is_dir():
                out.write(f"경고: --{k.replace('_', '-')} 폴더 없음 → 그 층은 미실행으로 집계: {v}\n".encode("utf-8"))
        abs_in = {k: (str(Path(getattr(ns, k)).resolve()) if getattr(ns, k) else None)
                  for k in ("unit_dir", "integration_dir", "e2e_dir", "scenarios", "req", "defects", "risks")}
        rel_in = {}
        for k, v in abs_in.items():
            if v is None:
                rel_in[k] = None
                continue
            try:
                rel_in[k] = Path(os.path.relpath(v, out_dir)).as_posix()
            except ValueError as e:
                raise InputError(f"보고서 기준 상대 경로를 만들 수 없음: {v}") from e
        a = build(abs_in, run_ts, rel_in, parse_junit_tree, abs_in["defects"], abs_in["risks"])
        b = build(abs_in, run_ts, rel_in, recount_junit, abs_in["defects"], abs_in["risks"])
        same = json.dumps(json_view(a), ensure_ascii=False, default=str) == json.dumps(json_view(b), ensure_ascii=False, default=str)
        out_dir.mkdir(parents=True, exist_ok=True)
        rp = out_dir / f"{DOC_ID}_테스트결과보고서_{run_ts}.md"
        jp = out_dir / f"{DOC_ID}_테스트집계_{run_ts}.json"
        status = "검증 (수치·링크는 `--verify-only` 자체 대조 PASS — JUnit 원본 재집계와 일치)"
        rp.write_text(render_report(a, out_dir, status), encoding="utf-8", newline="\n")
        jv = json_view(a)
        jv["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
        jp.write_text(json.dumps(jv, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
        ok, msgs = verify(rp)
        if not same:
            ok = False
            msgs.insert(0, "집계(트리 순회) ≠ 재집계(스트리밍 카운터)")
        if not ok:
            rp.write_text(render_report(a, out_dir, "초안 (자체 대조 FAIL — 수치를 믿지 말 것)"), encoding="utf-8", newline="\n")
        out.write((f"RUN_TS={run_ts}\n보고서: {rp}\n집계: {jp}\n판정: {a['verdict']}"
                   + (f" (미충족: {', '.join(a['unmet'])})" if a["unmet"] else "") + "\n"
                   f"자체 대조: {'PASS' if ok else 'FAIL'}\n" + "".join(f"  - {x}\n" for x in msgs)).encode("utf-8"))
        return 0 if ok else 1
    except InputError as e:
        out.write(f"입력 오류: {e}\n".encode("utf-8"))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
