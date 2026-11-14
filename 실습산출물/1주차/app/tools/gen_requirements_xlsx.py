"""요구사항 정본(Markdown) → 요구사항 명세서(Excel) 생성·검증.

정본: P2_분석/W1-P2-01_요구사항정본.md  (Excel은 파생 산출물 — 수정은 항상 정본에서)
출력: P2_분석/W1-P2-02_요구사항명세서.xlsx

사용 (산출물 루트 실습산출물/1주차 에서):
  uv run --with openpyxl app/tools/gen_requirements_xlsx.py            # 생성
  uv run --with openpyxl app/tools/gen_requirements_xlsx.py --verify   # 다시 읽어 정본과 비교
옵션: --src <정본.md> --out <명세서.xlsx>
종료 코드: 0 = 성공/PASS, 1 = FAIL
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SRC = ROOT / "P2_분석" / "W1-P2-01_요구사항정본.md"
DEFAULT_OUT = ROOT / "P2_분석" / "W1-P2-02_요구사항명세서.xlsx"

SHEETS = ["표지", "개요", "기능요구", "비기능요구", "추적표", "변경이력"]
SCENARIOS = ["S1", "S2", "S3", "S4"]
SERVICES = ["web", "api-gateway", "chat-service", "catalog-service", "agent-orchestrator", "retrieval-service"]
PRIORITIES = ["Must", "Should", "Could", "Won't"]
STATUSES = ["초안", "확정", "구현", "검증"]

FR_HEADERS = ["ID", "구분", "요구사항명", "설명", "EARS 수용기준", "우선순위", "관련 시나리오", "담당 서비스", "검증 방법", "상태", "출처"]
FR_REQUIRED = FR_HEADERS  # 기능요구는 모든 열 필수
NFR_HEADERS = ["ID", "분류", "요구사항", "목표값", "측정 방법", "출처"]
NFR_REQUIRED = NFR_HEADERS
TRACE_HEADERS = ["FR", "요구사항명", *SCENARIOS, *SERVICES, "테스트ID"]
TRACE_REQUIRED = ["FR", "요구사항명"]  # 테스트ID는 W1-P5-01에서 채움
HISTORY_HEADERS = ["버전", "일자", "작성자", "변경 내용"]

THIN = Side(style="thin", color="999999")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")
MARK = "●"


# ---------------------------------------------------------------- 정본 파싱
def _section(text: str, prefix: str) -> str:
    m = re.search(rf"^## {re.escape(prefix)}.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        raise ValueError(f"정본에 '## {prefix}' 절이 없습니다")
    return m.group(1)


def _table(block: str, header_first: str) -> list[dict[str, str]]:
    """block 안에서 첫 열 머리글이 header_first 인 Markdown 표를 dict 목록으로 읽는다."""
    lines = block.splitlines()
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells and cells[0] == header_first:
            header = cells
            rows = []
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                vals = [c.strip() for c in row.strip().strip("|").split("|")]
                rows.append(dict(zip(header, vals)))
            return rows
    raise ValueError(f"머리글 '{header_first}' 표를 찾지 못했습니다")


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _plain(s: str) -> str:
    return s.replace("`", "").replace("**", "")


def parse_source(src: Path) -> dict:
    text = src.read_text(encoding="utf-8")
    meta = {r["항목"]: _plain(r["내용"]) for r in _table(text.split("## 1.")[0], "항목")}
    title = re.search(r"^# (.+)$", text, re.M).group(1).strip()
    scope = _table(_section(text, "1."), "구분")
    fr = _table(_section(text, "2."), "ID")
    ac = _table(_section(text, "3."), "AC ID")
    nfr = _table(_section(text, "4."), "ID")
    trace_sec = _section(text, "5.")
    sc_trace = _table(trace_sec, "시나리오")
    svc_trace = _table(trace_sec, "FR")
    glossary = _table(_section(text, "6."), "용어")
    history = _table(_section(text, "8."), "버전")
    return dict(title=title, meta=meta, scope=scope, fr=fr, ac=ac, nfr=nfr,
                sc_trace=sc_trace, svc_trace=svc_trace, glossary=glossary, history=history)


def ac_text(ac_rows: list[dict], fr_id: str) -> str:
    return "\n".join(f"{a['AC ID']} [{a['EARS 패턴']}] {_plain(a['수용기준'])}" for a in ac_rows if a["FR"] == fr_id)


# ---------------------------------------------------------------- 서식
def _header(ws, row: int, headers: list[str]) -> None:
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.fill, cell.font, cell.border = HEAD_FILL, HEAD_FONT, BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _grid(ws, headers: list[str], rows: list[list], widths: list[int], header_row: int = 1) -> None:
    _header(ws, header_row, headers)
    for r, vals in enumerate(rows, header_row + 1):
        for c, v in enumerate(vals, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.alignment, cell.border = WRAP, BORDER
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    last = header_row + max(len(rows), 1)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{last}"


def _dropdown(ws, col_letter: str, values: list[str], first: int, last: int) -> None:
    dv = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=False,
                        showErrorMessage=True, errorTitle="허용되지 않는 값", error="목록에서 고르세요: " + "/".join(values))
    ws.add_data_validation(dv)
    dv.add(f"{col_letter}{first}:{col_letter}{last}")


# ---------------------------------------------------------------- 정본 → 시트 기대값
COVER_KEYS = ["문서명", "문서 ID", "버전", "작성일", "작성자", "정본", "주의"]


def expected_sheets(d: dict, src: Path) -> dict[str, tuple[list[str], list[list[str]]]]:
    """시트별 (머리글, 데이터 행) — 생성과 검증이 같은 기대값을 쓴다."""
    cover = [
        ["문서명", "요구사항 명세서 — 리테일·홍보 챗봇 MVP"],
        ["문서 ID", "W1-P2-02 (정본: " + d["meta"]["문서 ID"] + ")"],
        ["버전", d["history"][-1]["버전"]],
        ["작성일", d["meta"]["작성일"]],
        ["작성자", d["history"][-1]["작성자"]],
        ["정본", _rel(src).replace("\\", "/")],
        ["주의", "이 파일은 정본에서 생성한 파생 산출물입니다. 수정은 정본에서 하고 다시 생성하세요."],
    ]
    purpose = ("온·오프라인 패션·리빙 리테일 기업(가상)의 고객 상담과 마케팅 홍보 업무를 돕는 로컬 챗봇 MVP의 "
               "기능·비기능 요구를 검증 가능한 형태(EARS 수용기준)로 정의한다.")
    overview = [["목적", purpose]] + [[r["구분"], _plain(r["내용"])] for r in d["scope"]]
    overview += [["요구 수", f"FR {len(d['fr'])} · AC {len(d['ac'])} · NFR {len(d['nfr'])}"]]
    overview += [["용어: " + g["용어"], _plain(g["정의"])] for g in d["glossary"]]
    fr_rows = [[f["ID"], f["구분"], f["요구사항명"], _plain(f["설명"]), ac_text(d["ac"], f["ID"]), f["우선순위"],
                f["관련 시나리오"], f["담당 서비스"], f["검증 방법"], f["상태"], _plain(f["출처"])] for f in d["fr"]]
    nfr_rows = [[n["ID"], n["분류"], _plain(n["요구사항"]), _plain(n["목표값"]), _plain(n["측정 방법"]), _plain(n["출처"])]
                for n in d["nfr"]]
    svc_map = {r["FR"]: r for r in d["svc_trace"]}
    trace_rows = []
    for f in d["fr"]:
        scs = re.split(r"[,\s]+", f["관련 시나리오"])
        row = [f["ID"], f["요구사항명"]] + [MARK if s in scs else "" for s in SCENARIOS]
        row += [svc_map[f["ID"]].get(s, "") for s in SERVICES]
        row.append(svc_map[f["ID"]].get("테스트ID", ""))  # 테스트ID — 정본 §5.2 끝 열(W1-P5-01에서 추가)
        trace_rows.append(row)
    history = [[h[k] for k in HISTORY_HEADERS] for h in d["history"]]
    return {
        "표지": (["항목", "내용"], cover),
        "개요": (["항목", "내용"], overview),
        "기능요구": (FR_HEADERS, fr_rows),
        "비기능요구": (NFR_HEADERS, nfr_rows),
        "추적표": (TRACE_HEADERS, trace_rows),
        "변경이력": (HISTORY_HEADERS, history),
    }


# ---------------------------------------------------------------- 생성
WIDTHS = {"표지": [14, 80], "개요": [22, 100], "기능요구": [8, 14, 20, 48, 70, 10, 16, 26, 18, 8, 30],
          "비기능요구": [9, 14, 46, 36, 60, 24], "추적표": [8, 22] + [6] * 4 + [12] * 6 + [18], "변경이력": [8, 12, 26, 70]}


def build(src: Path, out: Path) -> None:
    d = parse_source(src)
    exp = expected_sheets(d, src)
    wb = Workbook()
    wb.remove(wb.active)
    for name in SHEETS:
        headers, rows = exp[name]
        ws = wb.create_sheet(name)
        _grid(ws, headers, rows, WIDTHS[name])
    wb["표지"].auto_filter.ref = None
    last = 1 + len(exp["기능요구"][1])
    _dropdown(wb["기능요구"], "F", PRIORITIES, 2, last)
    _dropdown(wb["기능요구"], "J", STATUSES, 2, last)
    for row in wb["추적표"].iter_rows(min_row=2, min_col=3, max_col=12):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="top")
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"생성: {_rel(out)}  (FR {len(d['fr'])} · AC {len(d['ac'])} · NFR {len(d['nfr'])})")


# ---------------------------------------------------------------- 검증
def _sheet_rows(ws, headers: list[str]) -> list[dict]:
    got = [c.value for c in ws[1]]
    if got[:len(headers)] != headers:
        raise ValueError(f"[{ws.title}] 머리글 불일치: {got}")
    return [dict(zip(headers, [("" if v is None else str(v)) for v in r]))
            for r in ws.iter_rows(min_row=2, max_col=len(headers), values_only=True) if r[0] is not None]


def verify(src: Path, out: Path) -> int:
    d = parse_source(src)
    wb = load_workbook(out)
    checks: list[tuple[str, str, bool, str]] = []

    checks.append(("시트 6개·순서", " / ".join(SHEETS), wb.sheetnames == SHEETS, " / ".join(wb.sheetnames)))

    fr_x = _sheet_rows(wb["기능요구"], FR_HEADERS)
    nfr_x = _sheet_rows(wb["비기능요구"], NFR_HEADERS)
    tr_x = _sheet_rows(wb["추적표"], TRACE_HEADERS)
    hi_x = _sheet_rows(wb["변경이력"], HISTORY_HEADERS)
    ac_x = [ln for f in fr_x for ln in f["EARS 수용기준"].splitlines() if ln.startswith("AC-")]

    checks.append(("FR 개수", str(len(d["fr"])), len(fr_x) == len(d["fr"]), str(len(fr_x))))
    checks.append(("AC 개수", str(len(d["ac"])), len(ac_x) == len(d["ac"]), str(len(ac_x))))
    checks.append(("NFR 개수", str(len(d["nfr"])), len(nfr_x) == len(d["nfr"]), str(len(nfr_x))))

    # 내용 일치 — 6개 시트의 모든 셀을 정본 기대값과 비교(머리글 포함)
    exp = expected_sheets(d, src)
    cell_diff: list[str] = []
    for name in SHEETS:
        headers, rows = exp[name]
        ws = wb[name]
        got_head = ["" if c.value is None else str(c.value) for c in ws[1]]
        if got_head != headers:
            cell_diff.append(f"{name}!머리글")
        got_rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(min_row=2, values_only=True)]
        if len(got_rows) != len(rows):
            cell_diff.append(f"{name}!행수 {len(got_rows)}≠{len(rows)}")
        for er, gr in zip(rows, got_rows):
            gr = gr + [""] * (len(headers) - len(gr))
            for h, ev, gv in zip(headers, er, gr):
                if str(ev) != gv:
                    cell_diff.append(f"{name}!{er[0][:12]}.{h}")
            if len(gr) > len(headers) and any(gr[len(headers):]):
                cell_diff.append(f"{name}!{er[0][:12]}.머리글 밖 값")
    checks.append(("전체 셀 = 정본(6개 시트 모든 행·열)", "차이 0", not cell_diff, ",".join(cell_diff[:8]) or "0"))
    n_cells = sum(len(h) * (len(r) + 1) for h, r in exp.values())
    ac_ids_x = sorted(ln.split()[0] for ln in ac_x)
    checks.append(("AC ID 집합 = 정본", "차이 0", ac_ids_x == sorted(a["AC ID"] for a in d["ac"]), f"{len(ac_ids_x)}개"))

    # 필수 셀 공란
    blanks = [f"기능요구!{r['ID']}.{h}" for r in fr_x for h in FR_REQUIRED if not r[h].strip()]
    blanks += [f"비기능요구!{r['ID']}.{h}" for r in nfr_x for h in NFR_REQUIRED if not r[h].strip()]
    blanks += [f"추적표!{r['FR']}.{h}" for r in tr_x for h in TRACE_REQUIRED if not r[h].strip()]
    blanks += [f"추적표!{r['FR']}.시나리오" for r in tr_x if not any(r[s] for s in SCENARIOS)]
    blanks += [f"추적표!{r['FR']}.서비스" for r in tr_x if not any(r[s] for s in SERVICES)]
    blanks += [f"변경이력!{r['버전']}.{h}" for r in hi_x for h in HISTORY_HEADERS if not r[h].strip()]
    cover = {r[0].value: r[1].value for r in wb["표지"].iter_rows(min_row=2)}
    blanks += [f"표지!{k}" for k in ("문서명", "버전", "작성일", "작성자") if not cover.get(k)]
    checks.append(("필수 셀 공란", "0", not blanks, ",".join(blanks[:10]) or "0"))

    # 추적표 = 정본 추적표
    sc_x = {s: sorted(r["FR"] for r in tr_x if r[s] == MARK) for s in SCENARIOS}
    sc_src = {r["시나리오"].split()[0]: sorted(set(re.findall(r"FR-\d{2}", r["전용 FR"] + " " + r["공통 FR"])))
              for r in d["sc_trace"]}
    checks.append(("추적표 시나리오×FR = 정본 5.1", "차이 0", sc_x == sc_src, "일치" if sc_x == sc_src else "불일치"))
    svc_src = {r["FR"]: [s for s in SERVICES if r.get(s)] for r in d["svc_trace"]}
    svc_x = {r["FR"]: [s for s in SERVICES if r[s]] for r in tr_x}
    checks.append(("추적표 FR×서비스 = 정본 5.2", "차이 0", svc_x == svc_src, "일치" if svc_x == svc_src else "불일치"))
    # 테스트ID(W1-P5-01~): 정본 §5.2 에 열이 있으면 Excel 값이 같고 공란이 없어야 한다
    if any("테스트ID" in r for r in d["svc_trace"]):
        tid_src = {r["FR"]: r.get("테스트ID", "").strip() for r in d["svc_trace"]}
        tid_x = {r["FR"]: (r["테스트ID"] or "").strip() for r in tr_x}
        tid_blank = sorted(k for k, v in tid_x.items() if not v)
        checks.append(("추적표 테스트ID = 정본 5.2·공란 0", "차이 0·공란 0", tid_x == tid_src and not tid_blank,
                       ("공란 " + ",".join(tid_blank)) if tid_blank else ("일치" if tid_x == tid_src else "불일치")))

    # 서식
    ws = wb["기능요구"]
    dvs = {str(dv.sqref): dv.formula1 for dv in ws.data_validations.dataValidation}
    prio_ok = any(k.startswith("F2") and all(p in v for p in PRIORITIES) for k, v in dvs.items())
    stat_ok = any(k.startswith("J2") and all(s in v for s in STATUSES) for k, v in dvs.items())
    checks.append(("우선순위 드롭다운(F열)", "Must/Should/Could/Won't", prio_ok, str(dvs)))
    checks.append(("상태 드롭다운(J열)", "초안/확정/구현/검증", stat_ok, ""))
    bad_vals = [r["ID"] for r in fr_x if r["우선순위"] not in PRIORITIES or r["상태"] not in STATUSES]
    checks.append(("우선순위·상태 값 ∈ 목록", "위반 0", not bad_vals, ",".join(bad_vals) or "0"))
    fmt_bad = [n for n in SHEETS[1:] if not wb[n].freeze_panes or not wb[n].auto_filter.ref]
    checks.append(("머리글 고정·자동 필터(표지 제외)", "누락 0", not fmt_bad, ",".join(fmt_bad) or "0"))
    wrap_bad = [n for n in SHEETS if not wb[n]["A2"].alignment.wrap_text and n != "추적표"]
    checks.append(("줄바꿈·테두리", "누락 0", not wrap_bad and wb["기능요구"]["E2"].border.left.style == "thin",
                   ",".join(wrap_bad) or "OK"))

    ok = all(c[2] for c in checks)
    print(f"# verify — {_rel(out)} ↔ {_rel(src)}  (비교한 셀 {n_cells}개)")
    print("\n| 검사 | 기준 | 결과 | 값 |\n|---|---|---|---|")
    for name, crit, passed, val in checks:
        print(f"| {name} | {crit} | {'PASS' if passed else 'FAIL'} | {val[:120]} |")
    print("\n| 시트 | 데이터 행 수(머리글 제외) | 열 수 |\n|---|---|---|")
    for n in wb.sheetnames:
        w = wb[n]
        print(f"| {n} | {w.max_row - 1} | {w.max_column} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    src, out = DEFAULT_SRC, DEFAULT_OUT
    if "--src" in argv:
        src = Path(argv[argv.index("--src") + 1]).resolve()
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1]).resolve()
    if "--verify" in argv:
        if not out.exists():  # 없는 파일을 만들어 놓고 자기 자신과 비교하지 않는다
            print(f"FAIL: 명세서 없음 — {_rel(out)}. 먼저 생성하세요(--verify 없이 실행).")
            return 1
        return verify(src, out)
    build(src, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
