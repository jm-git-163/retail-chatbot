"""W1-P8-03 산출물 정합성 검사 — 요약 문서·산출물 목록의 경로 실재, 단계 폴더 파일 이름 규칙, FR 수, (선택) 접속 주소.

사용(산출물 루트 실습산출물/1주차 에서):
  python app/tools/check_deliverables.py [--root DIR] [--summary F] [--index F] [--req F] [--urls-output F] [--json OUT]

판정 규칙
  D1 산출물 목록(00_산출물목록.md): 표의 '경로' 칸에 있는 모든 백틱 경로 + 모든 칸의 상대 링크 대상이 실제로 있다.
  D2 요약 문서(1주차_실습요약.md): 모든 상대 링크 대상 + 경로처럼 생긴 백틱(공백 없음, 접두 P1_~P8_·app/·../·00_·1주차_)이 실제로 있다.
     경로 해석(D1·D2 공통): 기준 = 산출물 루트(요약·목록 모두 루트에 있다). `<RUN_TS>` = 숫자 10자리,
     `{a,b}` = 쉼표 목록, `{1..4}` = 정수 범위, `*`·`?` = glob. 펼친 패턴마다 일치하는 파일·폴더가 1개 이상이어야 한다.
     http(s)·mailto 링크와 `#` 앵커만 있는 링크는 보지 않는다. 링크의 `#앵커` 부분은 떼고 본다.
  D3 단계 폴더: P1_~P8_ 폴더 8개가 모두 있고(번호 중복 없음), 각 폴더 **최상위 파일** 이름이
     `W{주차}-P{폴더번호}-{두 자리}_{설명}.{확장자}` 를 따른다.
     제외 규칙: (1) 하위 폴더(evidence·results·e2e·adr·api·agent·screens 등)와 그 안의 파일은 보지 않는다 —
     실행 결과(<RUN_TS>)·설계 부속물의 이름은 각 과제 규칙을 따른다. (2) 빈 폴더 유지용 `.gitkeep` 은 제외한다.
  D4 FR 수: 요약 문서 '## 1.' 절의 FR 표(`| FR-nn |` 로 시작하는 행)의 FR ID 집합 = 정본 §2 FR 표의 ID 집합, 중복 0.
  D5 (선택) --urls-output 파일(urls.ps1 출력 저장본)에 `http://localhost:8080` 이 있다. 인자가 없으면 '미실행'(PASS 아님).

종료 코드: 실행한 규칙 중 FAIL 이 있으면 1, 아니면 0. 판정하지 않는 것: 파일 내용의 정확성, 상태 값의 사실 여부(사람·qc 판정).
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH_PREFIX = re.compile(r"^(P[1-8]_|app/|\.\./|00_|\d+주차_)")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
TICK = re.compile(r"`([^`]+)`")
FR_ROW = re.compile(r"^\|\s*(FR-\d{2})\s*\|")


def week_of(root: Path) -> int:
    m = re.search(r"(\d+)주차", root.name)
    return int(m.group(1)) if m else 1


def expand_braces(p: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", p)
    if not m:
        return [p]
    body = m.group(1)
    rng = re.fullmatch(r"(\d+)\.\.(\d+)", body)
    if rng:
        a, b = int(rng.group(1)), int(rng.group(2))
        items = [str(i) for i in range(a, b + 1)]
    else:
        items = [s.strip() for s in body.split(",")]
    out: list[str] = []
    for it in items:
        out.extend(expand_braces(p[: m.start()] + it + p[m.end():]))
    return out


def resolve(root: Path, pattern: str) -> list[tuple[str, bool]]:
    """패턴을 펼쳐 (펼친 패턴, 일치 여부) 목록을 돌려준다."""
    pat = pattern.strip().replace("<RUN_TS>", "[0-9]" * 10)
    res = []
    for p in expand_braces(pat):
        p = p.rstrip("/") or "."
        full = str(root / p)
        hit = bool(glob.glob(full)) if any(ch in p for ch in "*?[") else Path(full).exists()
        res.append((p, hit))
    return res


def table_rows(text: str):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|") and not re.fullmatch(r"\|[\s:|-]+\|", s):
            yield [c.strip() for c in s.strip("|").split("|")]


def link_targets(text: str) -> list[str]:
    out = []
    for t in LINK.findall(text):
        if re.match(r"^(https?:|mailto:|#)", t):
            continue
        out.append(t.split("#", 1)[0])
    return [t for t in out if t]


def check_paths(root: Path, items: list[tuple[str, str]]) -> dict:
    missing = []
    checked = 0
    for where, pat in items:
        for p, hit in resolve(root, pat):
            checked += 1
            if not hit:
                missing.append(f"{where}: {p}")
    return {"status": "FAIL" if missing else "PASS", "checked": checked, "missing": missing}


def d1_index(root: Path, index: Path) -> dict:
    if not index.exists():
        return {"status": "FAIL", "checked": 0, "missing": [f"목록 파일 없음: {index}"]}
    text = index.read_text(encoding="utf-8")
    items: list[tuple[str, str]] = []
    col = None
    for cells in table_rows(text):
        if "경로" in cells and "ID" in cells:
            col = cells.index("경로")
            continue
        if col is None or len(cells) <= col:
            continue
        rid = cells[0]
        for span in TICK.findall(cells[col]):
            items.append((f"{rid} 경로칸", span))
    for t in link_targets(text):
        items.append(("링크", t))
    r = check_paths(root, items)
    if col is None:
        r["status"] = "FAIL"
        r["missing"].append("'ID'·'경로' 열이 있는 표를 찾지 못함")
    return r


def d2_summary(root: Path, summary: Path) -> dict:
    if not summary.exists():
        return {"status": "FAIL", "checked": 0, "missing": [f"요약 문서 없음: {summary}"]}
    text = summary.read_text(encoding="utf-8")
    items = [("링크", t) for t in link_targets(text)]
    for span in TICK.findall(text):
        if not re.search(r"\s", span) and PATH_PREFIX.match(span):
            items.append(("백틱", span))
    return check_paths(root, items)


STAGE = re.compile(r"^P([1-8])_")


def d3_names(root: Path) -> dict:
    wk = week_of(root)
    bad = []
    nums: dict[int, list[str]] = {}
    for d in sorted(root.iterdir()):
        m = STAGE.match(d.name)
        if d.is_dir() and m:
            nums.setdefault(int(m.group(1)), []).append(d.name)
    for n in range(1, 9):
        if n not in nums:
            bad.append(f"단계 폴더 없음: P{n}_*")
        elif len(nums[n]) > 1:
            bad.append(f"단계 번호 중복: {nums[n]}")
    checked = 0
    for n, names in sorted(nums.items()):
        rule = re.compile(rf"^W{wk}-P{n}-\d{{2}}_[^\s/\\]+\.[A-Za-z0-9]+$")
        for name in names:
            for f in sorted((root / name).iterdir()):
                if f.is_dir() or f.name == ".gitkeep":
                    continue
                checked += 1
                if not rule.match(f.name):
                    bad.append(f"{name}/{f.name}")
    return {"status": "FAIL" if bad else "PASS", "checked": checked, "bad": bad}


def section(text: str, head_prefix: str) -> str:
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            on = line.startswith(head_prefix)
            continue
        if on:
            out.append(line)
    return "\n".join(out)


def fr_ids(text: str) -> list[str]:
    return [m.group(1) for line in text.splitlines() if (m := FR_ROW.match(line.strip()))]


def d4_fr(summary: Path, req: Path) -> dict:
    if not summary.exists() or not req.exists():
        return {"status": "FAIL", "detail": "요약 또는 정본 파일 없음"}
    s = fr_ids(section(summary.read_text(encoding="utf-8"), "## 1."))
    r = fr_ids(section(req.read_text(encoding="utf-8"), "## 2."))
    dup = sorted({x for x in s if s.count(x) > 1})
    ok = bool(r) and len(s) == len(r) and set(s) == set(r) and not dup
    return {"status": "PASS" if ok else "FAIL", "summary_count": len(s), "req_count": len(r),
            "only_summary": sorted(set(s) - set(r)), "only_req": sorted(set(r) - set(s)), "duplicates": dup}


def read_any(p: Path) -> str:
    b = p.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp949"):
        try:
            t = b.decode(enc)
            if "\x00" not in t:
                return t
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace")


def d5_urls(urls_output: Path | None) -> dict:
    if urls_output is None:
        return {"status": "미실행", "detail": "--urls-output 없음(urls.ps1 출력 저장본이 필요 — 클러스터 기동 후)"}
    if not urls_output.exists():
        return {"status": "FAIL", "detail": f"파일 없음: {urls_output}"}
    ok = "http://localhost:8080" in read_any(urls_output)
    return {"status": "PASS" if ok else "FAIL", "detail": "http://localhost:8080 " + ("있음" if ok else "없음")}


def run(root: Path, summary: Path, index: Path, req: Path, urls_output: Path | None) -> dict:
    return {
        "D1 산출물목록 경로": d1_index(root, index),
        "D2 요약 문서 경로": d2_summary(root, summary),
        "D3 단계 폴더 파일 이름": d3_names(root),
        "D4 FR 수 = 정본": d4_fr(summary, req),
        "D5 접속 주소(urls.ps1)": d5_urls(urls_output),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--summary", type=Path)
    ap.add_argument("--index", type=Path)
    ap.add_argument("--req", type=Path)
    ap.add_argument("--urls-output", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    root = a.root.resolve()
    wk = week_of(root)
    summary = a.summary or root / f"{wk}주차_실습요약.md"
    index = a.index or root / "00_산출물목록.md"
    req = a.req or root / "P2_분석" / f"W{wk}-P2-01_요구사항정본.md"
    res = run(root, summary, index, req, a.urls_output)
    fail = False
    for k, v in res.items():
        st = v["status"]
        fail |= st == "FAIL"
        extra = {kk: vv for kk, vv in v.items() if kk != "status"}
        print(f"[{st}] {k} — {json.dumps(extra, ensure_ascii=False)}")
    print("종합:", "FAIL" if fail else "PASS(실행한 규칙 기준, '미실행' 규칙은 PASS 아님)")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_bytes((json.dumps(res, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 1 if fail else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
