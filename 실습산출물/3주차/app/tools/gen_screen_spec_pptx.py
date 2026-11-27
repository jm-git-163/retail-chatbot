"""화면설계서 PPT 생성·검증(W1-P3-03).

입력: P3_설계/screens/screen_spec.json(정본), SCR-0n.png(1440×900 캡처), SCR-0n.boxes.json(구성요소 좌표)
출력: P3_설계/W1-P3-03_화면설계서.pptx — 표지, 화면 목록, 화면별 1장
      (캡처 + 대상 요소 테두리 + 이미지 밖 여백의 번호 배지 + 지시선 + 구성요소 표 + 이벤트·호출 API·관련 FR)

번호 배지는 캡처 이미지 바깥(왼쪽·오른쪽 여백)에만 둔다 → 화면의 값·라벨을 가리지 않는다.
대상 요소에는 채우기 없는 테두리만 그리고, 배지와 테두리를 지시선으로 잇는다.

사용(산출물 루트에서):
  uv run --with python-pptx==1.0.2 app/tools/gen_screen_spec_pptx.py                         # 생성
  uv run --with python-pptx==1.0.2 app/tools/gen_screen_spec_pptx.py --verify [--pptx 파일]   # 다시 읽어 검증
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
SCREENS = ROOT / "P3_설계" / "screens"
OUT = ROOT / "P3_설계" / "W1-P3-03_화면설계서.pptx"
FONT = "Malgun Gothic"
ACCENT = RGBColor(0x2F, 0x6F, 0x5E)
MARKER = RGBColor(0xD9, 0x2D, 0x20)
TABLE_HEAD = ["번호", "요소", "설명", "data-testid"]
IMG_LEFT, IMG_TOP, IMG_W = Inches(0.62), Inches(1.0), Inches(7.0)
GUTTER_L = (Inches(0.12), Inches(0.52))     # 왼쪽 여백(배지 자리)
GUTTER_R = (IMG_LEFT + IMG_W + Inches(0.1), IMG_LEFT + IMG_W + Inches(0.5))
BADGE = Inches(0.26)
GAP = Inches(0.06)
TOL = Inches(0.02)
LANE = Inches(0.03)        # 지시선 세로 구간 사이 간격(배지마다 자기 차선)
STAGGER = Inches(0.035)    # 가로 진입 높이가 겹칠 때 아래로 미는 간격
MIN_OVERLAP = Inches(0.01) # 다른 지시선끼리 같은 직선 위에서 이만큼 넘게 겹치면 FAIL


def load_spec() -> dict:
    return json.loads((SCREENS / "screen_spec.json").read_text(encoding="utf-8"))


def key(c: dict) -> str:
    return f"{c['scope']}>{c['testid']}" if c.get("scope") else c["testid"]


def label(c: dict) -> str:
    return f"{c['scope']} › {c['testid']}" if c.get("scope") else c["testid"]


def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def layout(sc: dict, boxes: dict, vw: int, vh: int) -> list[dict]:
    """구성요소마다 테두리·배지·지시선(꺾은선 3구간) 좌표(EMU)를 계산한다(생성과 검증이 같은 계산을 쓴다).

    지시선: 배지 → 여백 안 세로 이동 → 대상 요소 '윗 테두리' 높이로 가로 진입.
    가로 구간이 다른 요소를 지나더라도 값 텍스트(세로 가운데)가 아니라 테두리 높이를 지나게 한다.
    좌·우는 가로 구간이 가로지르는 다른 요소 수가 적은 쪽(같으면 가까운 쪽)을 고른다.
    겹침 방지: 세로 구간은 배지마다 다른 x(차선), 가로 진입 높이가 다른 지시선과 STAGGER 안이면
    대상 테두리 안에서 아래로 민다 → 서로 다른 지시선이 같은 직선 위에 포개지지 않는다(verify 가 검사).
    """
    scale = IMG_W / vw
    img_h = int(vh * scale)
    img_r = IMG_LEFT + IMG_W
    rects = {c["no"]: (IMG_LEFT + int(boxes[key(c)]["x"] * scale), IMG_TOP + int(boxes[key(c)]["y"] * scale),
                       max(int(boxes[key(c)]["w"] * scale), 1), max(int(boxes[key(c)]["h"] * scale), 1)) for c in sc["components"]}

    def crossings(no: int, side: str) -> int:
        rx, ry, rw, rh = rects[no]
        y = ry + Emu(9000)                                   # 윗 테두리 바로 안쪽
        x0, x1 = (IMG_LEFT, rx) if side == "L" else (rx + rw, img_r)
        n = 0
        for other, (ox, oy, ow, oh) in rects.items():
            if other == no:
                continue
            if oy + Emu(20000) < y < oy + oh - Emu(20000) and ox < x1 and ox + ow > x0:
                n += 1
        return n

    items = []
    for c in sc["components"]:
        rx, ry, rw, rh = rects[c["no"]]
        cl, cr = crossings(c["no"], "L"), crossings(c["no"], "R")
        near_left = (rx - IMG_LEFT) <= (img_r - (rx + rw))
        side = "L" if (cl, not near_left) < (cr, near_left) else "R"
        items.append({"no": c["no"], "rect": rects[c["no"]], "side": side, "ty": ry + Emu(9000)})
    placed: list[dict] = []
    for it in sorted(items, key=lambda i: (i["ty"], i["no"])):  # 진입 높이 엇갈리기(테두리 안에서만)
        rx, ry, rw, rh = it["rect"]
        while any(abs(it["ty"] - q["ty"]) < STAGGER for q in placed) and it["ty"] + STAGGER <= ry + rh - Emu(9000):
            it["ty"] += STAGGER
        placed.append(it)
    for it in items:
        it["y"] = it["ty"] - BADGE // 2
    for side in ("L", "R"):                                # 같은 쪽 배지: 높이순(같으면 번호순)으로 겹치지 않게 배치
        col = sorted((i for i in items if i["side"] == side), key=lambda i: (round(i["y"] / BADGE), i["no"]))
        lo, hi = IMG_TOP, IMG_TOP + img_h - BADGE
        for k, it in enumerate(col):
            it["y"] = max(it["y"], lo if k == 0 else col[k - 1]["y"] + BADGE + GAP)
        for k in range(len(col) - 1, -1, -1):
            it = col[k]
            it["y"] = min(it["y"], hi if k == len(col) - 1 else col[k + 1]["y"] - BADGE - GAP)
    for side in ("L", "R"):
        col = [i for i in items if i["side"] == side]
        g = GUTTER_L if side == "L" else GUTTER_R
        bx0 = g[0] + (g[1] - g[0] - BADGE) // 2
        # 차선 폭: 배지 가장자리와 캡처 가장자리 사이(양끝 0.02in 여유)를 배지 수로 나눈다(최대 LANE)
        room = (IMG_LEFT - (bx0 + BADGE)) if side == "L" else (bx0 - img_r)
        step = min(LANE, (room - Inches(0.04)) // max(len(col) - 1, 1))

        def route(order: list[dict]) -> dict[int, list]:
            out = {}
            for k, it in enumerate(order):                    # k = 0 이 캡처에 가장 가까운 차선
                rx, ry, rw, rh = it["rect"]
                cy = it["y"] + BADGE // 2
                if side == "L":
                    gx = IMG_LEFT - Inches(0.02) - k * step
                    pts = [(bx0 + BADGE, cy), (gx, cy), (gx, it["ty"]), (rx, it["ty"])]
                else:
                    gx = img_r + Inches(0.02) + k * step
                    pts = [(bx0, cy), (gx, cy), (gx, it["ty"]), (rx + rw, it["ty"])]
                out[it["no"]] = list(zip(pts[:-1], pts[1:]))  # 3구간
            return out

        # 차선 순서 후보 중 겹침 0 → 교차 최소인 것을 고른다(결정적: 후보 순서·번호로 동률 해소)
        rise = lambda i: i["ty"] - (i["y"] + BADGE // 2)     # noqa: E731
        orders = [sorted(col, key=f) for f in (
            lambda i: (i["y"], i["no"]), lambda i: (-i["y"], i["no"]),
            lambda i: (abs(rise(i)), i["no"]), lambda i: (-abs(rise(i)), i["no"]),
            lambda i: (i["ty"], i["no"]), lambda i: (-i["ty"], i["no"]))]
        best = min((route(o) for o in orders), key=lambda r: (len(leader_overlaps(r)), leader_crossings(r)))
        for it in col:
            it["badge"] = (bx0, it["y"], BADGE, BADGE)
            it["leader"] = best[it["no"]]
    return items


def leader_crossings(leaders: dict[int, list]) -> int:
    """서로 다른 지시선의 가로·세로 구간이 끝점이 아닌 곳에서 엇갈리는 횟수(보기 좋은 차선 선택용)."""
    hs = [(no, min(a[0], b[0]), max(a[0], b[0]), a[1]) for no, ss in leaders.items() for a, b in ss if a[1] == b[1] and a[0] != b[0]]
    vs = [(no, min(a[1], b[1]), max(a[1], b[1]), a[0]) for no, ss in leaders.items() for a, b in ss if a[0] == b[0] and a[1] != b[1]]
    return sum(1 for n1, x0, x1, y in hs for n2, y0, y1, x in vs if n1 != n2 and x0 < x < x1 and y0 < y < y1)


def leader_overlaps(leaders: dict[int, list]) -> list[str]:
    """서로 다른 지시선의 구간이 같은 가로/세로 직선 위에서 MIN_OVERLAP 넘게 포개진 곳 목록."""
    segs = [(no, a, b) for no, ss in leaders.items() for a, b in ss]
    out = []
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            n1, (ax, ay), (bx, by) = segs[i]
            n2, (cx, cy), (dx, dy) = segs[j]
            if n1 == n2:
                continue
            if abs(ay - by) <= TOL and abs(cy - dy) <= TOL and abs(ay - cy) <= TOL:      # 둘 다 같은 높이의 가로
                ov = min(max(ax, bx), max(cx, dx)) - max(min(ax, bx), min(cx, dx))
            elif abs(ax - bx) <= TOL and abs(cx - dx) <= TOL and abs(ax - cx) <= TOL:    # 둘 다 같은 x의 세로
                ov = min(max(ay, by), max(cy, dy)) - max(min(ay, by), min(cy, dy))
            else:
                continue
            if ov > MIN_OVERLAP:
                out.append(f"{n1}↔{n2} {ov / 914400:.2f}in")
    return sorted(set(out))


def text(slide, x, y, w, h, s, size=12, bold=False, color=None, align=None, name=None):
    tb = slide.shapes.add_textbox(x, y, w, h)
    if name:
        tb.name = name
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


def info_blocks(sc: dict) -> list[tuple[str, list[str], int]]:
    return [("이벤트", sc["events"], Inches(5.3)), ("호출 API", sc["apis"], Inches(4.6)), ("관련 FR", [", ".join(sc["frs"])], Inches(2.7))]


def build() -> None:
    spec = load_spec()
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    s = prs.slides.add_slide(blank)
    text(s, Inches(0.8), Inches(2.2), Inches(11.5), Inches(1.0), spec["title"], 32, True, ACCENT, name="cover-title")
    text(s, Inches(0.8), Inches(3.3), Inches(11.5), Inches(2.6),
         f"문서 ID {spec['doc_id']} · 버전 {spec['version']} · 작성일 {spec['date']} · 1주차 P3 설계\n"
         f"화면 {len(spec['screens'])}개 · 캡처 {spec['viewport'][0]}×{spec['viewport'][1]}(Playwright, 목업 모드)\n"
         "정본: P3_설계/screens/screen_spec.json · 생성: app/tools/gen_screen_spec_pptx.py\n"
         "읽는 법: 빨간 테두리 = 설명 대상 요소, 이미지 밖 번호 = 오른쪽 표의 번호\n\n변경 이력\n" + "\n".join(f"· {h}" for h in spec["history"]),
         13, name="cover-meta")

    s = prs.slides.add_slide(blank)
    text(s, Inches(0.5), Inches(0.35), Inches(12), Inches(0.6), "화면 목록", 24, True, ACCENT)
    rows = [["화면 ID", "화면", "경로", "사용자", "캡처 상태", "관련 FR"]]
    rows += [[x["id"], x["name"], x["path"], x["actor"], x["state"], ", ".join(x["frs"])] for x in spec["screens"]]
    table(s, Inches(0.5), Inches(1.2), Inches(12.3), rows, [Inches(1.0), Inches(1.9), Inches(1.2), Inches(1.9), Inches(4.0), Inches(2.3)], size=11)

    vw, vh = spec["viewport"]
    for sc in spec["screens"]:
        s = prs.slides.add_slide(blank)
        text(s, Inches(0.35), Inches(0.25), Inches(6.5), Inches(0.6), f"{sc['id']} {sc['name']}", 22, True, ACCENT, name="title")
        text(s, Inches(6.0), Inches(0.3), Inches(7.0), Inches(0.6), f"{sc['path']} · {sc['actor']} · {sc['state']}", 10, align=PP_ALIGN.RIGHT)
        pic = s.shapes.add_picture(str(SCREENS / f"{sc['id']}.png"), IMG_LEFT, IMG_TOP, width=IMG_W)
        pic.name = "capture"
        boxes = json.loads((SCREENS / f"{sc['id']}.boxes.json").read_text(encoding="utf-8"))["boxes"]
        for it in layout(sc, boxes, vw, vh):
            rx, ry, rw, rh = it["rect"]
            o = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, rx, ry, rw, rh)
            o.name = f"outline-{it['no']}"
            o.fill.background()
            o.line.color.rgb = MARKER
            o.line.width = Pt(1.25)
            for k, ((x1, y1), (x2, y2)) in enumerate(it["leader"], start=1):
                ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
                ln.name = f"leader-{it['no']}-{k}"
                ln.line.color.rgb = MARKER
                ln.line.width = Pt(0.75)
            bx, by, bw, bh = it["badge"]
            m = s.shapes.add_shape(MSO_SHAPE.OVAL, bx, by, bw, bh)
            m.name = f"marker-{it['no']}"
            m.fill.solid()
            m.fill.fore_color.rgb = MARKER
            m.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            tf = m.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = str(it["no"])
            r.font.size, r.font.bold, r.font.name = Pt(9), True, FONT
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        rows = [TABLE_HEAD] + [[c["no"], c["element"], c["desc"], label(c)] for c in sc["components"]]
        table(s, Inches(8.25), IMG_TOP, Inches(4.85), rows, [Inches(0.4), Inches(0.95), Inches(2.2), Inches(1.3)], size=8)
        top = IMG_TOP + int(vh * IMG_W / vw) + Inches(0.08)
        x = IMG_LEFT
        for head, items, w in info_blocks(sc):
            text(s, x, top, w, Inches(1.4), head + "\n" + "\n".join(f"· {i}" for i in items), 9, name=f"info-{head}")
            x += w
    prs.save(OUT)
    print(f"생성: {OUT.relative_to(ROOT)} (슬라이드 {len(prs.slides)})")


def overlap(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def verify(out: Path = OUT) -> int:
    spec = load_spec()
    if not out.exists():
        print(f"FAIL: 화면설계서 없음 — {out}")
        return 1
    prs = Presentation(str(out))
    W, H = prs.slide_width, prs.slide_height
    checks: list[tuple[str, bool, str]] = []
    n = len(spec["screens"])
    checks.append(("슬라이드 수 = 2 + 화면 수", len(prs.slides) == 2 + n, f"{len(prs.slides)} (기대 {2 + n})"))
    if len(prs.slides) >= 1:
        cover = " ".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
        need = [spec["title"], spec["doc_id"], spec["version"], spec["date"], "변경 이력"]
        miss = [x for x in need if x not in cover]
        checks.append(("표지(제목·문서 ID·버전·작성일·변경 이력)", not miss, f"누락 {miss}" if miss else "OK"))
    if len(prs.slides) >= 2:
        tbls = [sh.table for sh in prs.slides[1].shapes if sh.has_table]
        ids = [tbls[0].cell(r, 0).text for r in range(1, len(tbls[0].rows))] if tbls else []
        checks.append(("화면 목록(화면 ID 행 = 명세)", ids == [x["id"] for x in spec["screens"]], str(ids)))
    vw, vh = spec["viewport"]
    rows_out = []
    overlaps_out: list[tuple[str, int]] = []
    for i, sc in enumerate(spec["screens"]):
        name = f"{sc['id']} 슬라이드"
        if 2 + i >= len(prs.slides):
            checks.append((name, False, "슬라이드 없음"))
            continue
        sl = prs.slides[2 + i]
        sh = {x.name: x for x in sl.shapes}
        bad: list[str] = []
        if sc["id"] not in (sh["title"].text_frame.text if "title" in sh else ""):
            bad.append("제목에 SCR ID 없음")
        pics = [x for x in sl.shapes if x.shape_type == MSO_SHAPE_TYPE.PICTURE]
        if len(pics) != 1:
            bad.append(f"이미지 {len(pics)}개")
        elif pics[0].image.sha1 != sha1(SCREENS / f"{sc['id']}.png"):
            bad.append("이미지 ≠ 캡처 파일(해시)")
        tables = [x.table for x in sl.shapes if x.has_table]
        if len(tables) != 1:
            bad.append(f"표 {len(tables)}개")
        else:
            t = tables[0]
            got = [[t.cell(r, c).text for c in range(4)] for r in range(len(t.rows))]
            want = [TABLE_HEAD] + [[str(c["no"]), c["element"], c["desc"], label(c)] for c in sc["components"]]
            if got != want:
                bad.append("표 내용 ≠ 명세")
        boxes = json.loads((SCREENS / f"{sc['id']}.boxes.json").read_text(encoding="utf-8"))
        if boxes["viewport"] != {"width": vw, "height": vh}:
            bad.append("캡처 뷰포트 불일치")
        missing = [key(c) for c in sc["components"] if key(c) not in boxes["boxes"]]
        if missing:
            bad.append(f"좌표 누락 {missing}")
            rows_out.append((sc["id"], 0, 0, 0))
            checks.append((name, False, "; ".join(bad)))
            continue
        img = (IMG_LEFT, IMG_TOP, IMG_W, int(vh * IMG_W / vw))
        expect = {it["no"]: it for it in layout(sc, boxes["boxes"], vw, vh)}
        markers = [x for x in sl.shapes if x.name.startswith("marker-")]
        if len(markers) != len(sc["components"]):
            bad.append(f"배지 {len(markers)}/{len(sc['components'])}")
        badge_rects = []
        for m in markers:
            no = int(m.name.split("-")[1])
            r = (m.left, m.top, m.width, m.height)
            badge_rects.append(r)
            e = expect.get(no)
            if m.text_frame.text != str(no):
                bad.append(f"배지 {no} 글자 '{m.text_frame.text}'")
            if not e or abs(m.left - e["badge"][0]) > TOL or abs(m.top - e["badge"][1]) > TOL:
                bad.append(f"배지 {no} 위치 ≠ 계산값")
            if overlap(r, img):
                bad.append(f"배지 {no} 가 캡처를 가림")
            if m.left < 0 or m.top < 0 or m.left + m.width > W or m.top + m.height > H:
                bad.append(f"배지 {no} 슬라이드 밖")
        for a in range(len(badge_rects)):
            for b in range(a + 1, len(badge_rects)):
                if overlap(badge_rects[a], badge_rects[b]):
                    bad.append("배지끼리 겹침")
        actual: dict[int, list] = {}
        for no, e in expect.items():
            o = sh.get(f"outline-{no}")
            if o is None or any(abs(v - w) > TOL for v, w in zip((o.left, o.top, o.width, o.height), e["rect"])):
                bad.append(f"테두리 {no} ≠ 요소 좌표")
            elif o.fill.type is not None and o.fill.type != 5:   # 5 = MSO_FILL.BACKGROUND(채우기 없음)
                bad.append(f"테두리 {no} 채우기 있음")
            segs = [sh.get(f"leader-{no}-{k}") for k in (1, 2, 3)]
            if all(x is not None for x in segs):
                actual[no] = [((x.begin_x, x.begin_y), (x.end_x, x.end_y)) for x in segs]
            if any(x is None for x in segs):
                bad.append(f"지시선 {no} 구간 누락")
            else:
                for x, (a, b) in zip(segs, e["leader"]):
                    got_pts = {(x.begin_x, x.begin_y), (x.end_x, x.end_y)}
                    if any(min(abs(px - qx) + abs(py - qy) for qx, qy in got_pts) > 2 * TOL for px, py in (a, b)):
                        bad.append(f"지시선 {no} 경로 ≠ 배지→테두리")
                        break
                ex, ey = e["leader"][-1][1]
                rx, ry, rw, rh = e["rect"]
                if not (ry <= ey <= ry + rh and (abs(ex - rx) <= TOL or abs(ex - (rx + rw)) <= TOL)):
                    bad.append(f"지시선 {no} 이 테두리에 닿지 않음")
        ov = leader_overlaps(actual)                         # 실제 도형 좌표로 계산
        if ov:
            bad.append(f"지시선끼리 겹침 {len(ov)}건: {', '.join(ov[:5])}")
        overlaps_out.append((sc["id"], len(ov)))
        for head, items, _ in info_blocks(sc):
            box = sh.get(f"info-{head}")
            want_txt = head + "\n" + "\n".join(f"· {x}" for x in items)
            if box is None or box.text_frame.text != want_txt:
                bad.append(f"{head} 칸 ≠ 명세")
        rows_out.append((sc["id"], len(markers), len(tables[0].rows) - 1 if tables else 0, len(pics)))
        checks.append((name, not bad, "; ".join(sorted(set(bad))) or
                       f"이미지 해시 일치 · 표 {len(sc['components'])}행 · 배지 {len(markers)}(이미지 밖·겹침 없음) · 테두리·지시선 일치 · 지시선 겹침 0 · 이벤트/API/FR 일치"))
    ok = all(c[1] for c in checks)
    print(f"# verify — {out.name}\n\n| 검사 | 결과 | 값 |\n|---|---|---|")
    for nm, p, v in checks:
        print(f"| {nm} | {'PASS' if p else 'FAIL'} | {v} |")
    print("\n| 슬라이드 | 화면 | 이미지 | 표 행 | 번호 배지 |\n|---|---|---|---|---|")
    print("| 1 | 표지 | - | - | - |\n| 2 | 화면 목록 | - | - | - |")
    for k, (sid, m, r, p) in enumerate(rows_out):
        print(f"| {3 + k} | {sid} | {p} | {r} | {m} |")
    print("\n| 화면 | 지시선 겹침(서로 다른 지시선, > 0.01in) |\n|---|---|")
    for sid, k in overlaps_out:
        print(f"| {sid} | {k} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--verify" in sys.argv:
        sys.exit(verify(Path(sys.argv[sys.argv.index("--pptx") + 1]) if "--pptx" in sys.argv else OUT))
    build()
