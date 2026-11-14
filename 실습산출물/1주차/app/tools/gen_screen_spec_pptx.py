"""화면설계서 PPT 생성·검증(W1-P3-03).

입력: P3_설계/screens/screen_spec.json(정본), SCR-0n.png(1440×900 캡처), SCR-0n.boxes.json(testid 좌표)
출력: P3_설계/W1-P3-03_화면설계서.pptx — 표지, 화면 목록, 화면별 1장(캡처 + 번호 마커 + 구성요소 표 + 이벤트·호출 API·관련 FR)

사용(산출물 루트에서):
  uv run --with python-pptx==1.0.2 app/tools/gen_screen_spec_pptx.py            # 생성
  uv run --with python-pptx==1.0.2 app/tools/gen_screen_spec_pptx.py --verify   # 다시 읽어 검증
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
SCREENS = ROOT / "P3_설계" / "screens"
OUT = ROOT / "P3_설계" / "W1-P3-03_화면설계서.pptx"
FONT = "Malgun Gothic"
ACCENT = RGBColor(0x2F, 0x6F, 0x5E)
MARKER = RGBColor(0xD9, 0x2D, 0x20)
TABLE_HEAD = ["번호", "요소", "설명", "data-testid"]
IMG_LEFT, IMG_TOP, IMG_W = Inches(0.35), Inches(0.95), Inches(7.6)


def load_spec() -> dict:
    return json.loads((SCREENS / "screen_spec.json").read_text(encoding="utf-8"))


def text(slide, x, y, w, h, s, size=12, bold=False, color=None, align=None):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(s.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        r = p.add_run()
        r.text = line
        r.font.size, r.font.bold, r.font.name = Pt(size), bold, FONT
        if color is not None:
            r.font.color.rgb = color
        if align is not None:
            p.alignment = align
    return tb


def table(slide, x, y, w, rows, widths, size=9):
    shp = slide.shapes.add_table(len(rows), len(rows[0]), x, y, w, Emu(int(Pt(18)) * len(rows)))
    t = shp.table
    for ci, cw in enumerate(widths):
        t.columns[ci].width = cw
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            cell = t.cell(ri, ci)
            cell.text = str(val)
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size, r.font.name, r.font.bold = Pt(size), FONT, ri == 0
            cell.margin_left = cell.margin_right = Pt(3)
            cell.margin_top = cell.margin_bottom = Pt(1)
    return shp


def build() -> None:
    spec = load_spec()
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    # 1) 표지
    s = prs.slides.add_slide(blank)
    text(s, Inches(0.8), Inches(2.4), Inches(11.5), Inches(1.0), spec["title"], 32, True, ACCENT)
    text(s, Inches(0.8), Inches(3.5), Inches(11.5), Inches(1.6),
         f"문서 ID {spec['doc_id']} · 1주차 P3 설계\n화면 {len(spec['screens'])}개 · 캡처 {spec['viewport'][0]}×{spec['viewport'][1]}(Playwright, 목업 모드 VITE_MOCK)\n"
         "정본: P3_설계/screens/screen_spec.json · 생성: app/tools/gen_screen_spec_pptx.py", 14)

    # 2) 화면 목록
    s = prs.slides.add_slide(blank)
    text(s, Inches(0.5), Inches(0.35), Inches(12), Inches(0.6), "화면 목록", 24, True, ACCENT)
    rows = [["화면 ID", "화면", "경로", "사용자", "캡처 상태", "관련 FR"]]
    rows += [[x["id"], x["name"], x["path"], x["actor"], x["state"], ", ".join(x["frs"])] for x in spec["screens"]]
    table(s, Inches(0.5), Inches(1.2), Inches(12.3), rows,
          [Inches(1.0), Inches(1.9), Inches(1.2), Inches(1.9), Inches(4.0), Inches(2.3)], size=11)

    # 3~) 화면별
    vw, vh = spec["viewport"]
    for sc in spec["screens"]:
        s = prs.slides.add_slide(blank)
        text(s, Inches(0.35), Inches(0.25), Inches(12.5), Inches(0.6), f"{sc['id']} {sc['name']}", 22, True, ACCENT)
        text(s, Inches(6.0), Inches(0.35), Inches(7.0), Inches(0.5), f"{sc['path']} · {sc['actor']} · {sc['state']}", 10, align=PP_ALIGN.RIGHT)
        pic = s.shapes.add_picture(str(SCREENS / f"{sc['id']}.png"), IMG_LEFT, IMG_TOP, width=IMG_W)
        scale = pic.width / vw
        boxes = json.loads((SCREENS / f"{sc['id']}.boxes.json").read_text(encoding="utf-8"))["boxes"]
        for c in sc["components"]:
            b = boxes[c["testid"]]
            d = Inches(0.28)
            cx = IMG_LEFT + int(b["x"] * scale) - d // 3
            cy = IMG_TOP + int(b["y"] * scale) - d // 3
            m = s.shapes.add_shape(MSO_SHAPE.OVAL, max(cx, 0), max(cy, 0), d, d)
            m.name = f"marker-{c['no']}"
            m.fill.solid()
            m.fill.fore_color.rgb = MARKER
            m.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            tf = m.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = str(c["no"])
            r.font.size, r.font.bold, r.font.name = Pt(9), True, FONT
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        rows = [TABLE_HEAD] + [[c["no"], c["element"], c["desc"], c["testid"]] for c in sc["components"]]
        table(s, Inches(8.15), IMG_TOP, Inches(4.9), rows, [Inches(0.4), Inches(1.0), Inches(2.25), Inches(1.25)], size=8)
        # 캡처 아래 3단(이벤트 | 호출 API | 관련 FR) — 세로로 쌓으면 API가 많은 화면에서 슬라이드 아래로 넘친다
        top = IMG_TOP + int(vh * scale) + Inches(0.08)
        cols = [("이벤트", sc["events"], Inches(5.2)), ("호출 API", sc["apis"], Inches(4.6)), ("관련 FR", [", ".join(sc["frs"])], Inches(2.8))]
        x = IMG_LEFT
        for head, items, w in cols:
            text(s, x, top, w, Inches(1.5), head + "\n" + "\n".join(f"· {i}" for i in items), 9)
            x += w
    prs.save(OUT)
    print(f"생성: {OUT.relative_to(ROOT)} (슬라이드 {len(prs.slides)})")


def verify(out: Path = OUT) -> int:
    spec = load_spec()
    if not out.exists():
        print(f"FAIL: 화면설계서 없음 — {out}")
        return 1
    prs = Presentation(str(out))
    checks: list[tuple[str, bool, str]] = []
    n = len(spec["screens"])
    checks.append(("슬라이드 수 = 2 + 화면 수", len(prs.slides) == 2 + n, f"{len(prs.slides)} (기대 {2 + n})"))
    rows_out = []
    for i, sc in enumerate(spec["screens"]):
        if 2 + i >= len(prs.slides):
            checks.append((f"{sc['id']} 슬라이드 존재", False, "슬라이드 없음"))
            continue
        sl = prs.slides[2 + i]
        texts = " ".join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame)
        pics = [sh for sh in sl.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
        tables = [sh.table for sh in sl.shapes if sh.has_table]
        markers = [sh for sh in sl.shapes if sh.name.startswith("marker-")]
        head = [tables[0].cell(0, c).text for c in range(4)] if tables else []
        ids = [tables[0].cell(r, 3).text for r in range(1, len(tables[0].rows))] if tables else []
        boxes = json.loads((SCREENS / f"{sc['id']}.boxes.json").read_text(encoding="utf-8"))
        missing = [c["testid"] for c in sc["components"] if not boxes["boxes"].get(c["testid"])]
        ok = (sc["id"] in texts and len(pics) == 1 and len(tables) == 1 and head == TABLE_HEAD
              and ids == [c["testid"] for c in sc["components"]] and len(markers) == len(sc["components"])
              and not missing and boxes["viewport"] == {"width": spec["viewport"][0], "height": spec["viewport"][1]}
              and all(x in texts for x in ("이벤트", "호출 API", "관련 FR")))
        rows_out.append((sc["id"], sc["id"] in texts, len(pics), len(tables), len(ids), len(markers), missing))
        checks.append((f"{sc['id']} 슬라이드(SCR ID·이미지 1·표 1·표 행 = 명세·마커 = 구성요소·좌표·이벤트/API/FR)", ok,
                       f"이미지 {len(pics)} · 표 {len(tables)} · 행 {len(ids)}/{len(sc['components'])} · 마커 {len(markers)} · 좌표 누락 {missing}"))
    all_ok = all(c[1] for c in checks)
    print(f"# verify — {out.name}\n\n| 검사 | 결과 | 값 |\n|---|---|---|")
    for name, ok, val in checks:
        print(f"| {name} | {'PASS' if ok else 'FAIL'} | {val} |")
    print("\n| 슬라이드 | 화면 | SCR ID | 이미지 | 표 | 표 행 | 마커 |\n|---|---|---|---|---|---|---|")
    print(f"| 1 | 표지 | - | - | - | - | - |\n| 2 | 화면 목록 | - | - | {sum(1 for sh in prs.slides[1].shapes if sh.has_table)} | - | - |")
    for k, (sid, has_id, p, t, r, m, _) in enumerate(rows_out):
        print(f"| {3 + k} | {sid} | {'있음' if has_id else '없음'} | {p} | {t} | {r} | {m} |")
    print(f"\n종합: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    if "--verify" in sys.argv:
        # --pptx <파일>: 음성 시험용으로 다른 파일을 검증
        sys.exit(verify(Path(sys.argv[sys.argv.index("--pptx") + 1]) if "--pptx" in sys.argv else OUT))
    build()
