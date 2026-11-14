"""gen_screen_spec_pptx.py --verify 음성 시험 — 생성된 PPT 사본을 변조해 검증기가 FAIL 하는지 확인한다.

사용: uv run --with python-pptx==1.0.2 app/tools/test_gen_screen_spec.py
(먼저 gen_screen_spec_pptx.py 로 정상 PPT를 만들어 둔다)
"""
from __future__ import annotations

import io
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu, Inches

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_screen_spec_pptx as g  # noqa: E402


def screen_slides(p):
    return list(p.slides)[2:]


def t_markers_origin(p):          # qc T1
    for sl in screen_slides(p):
        for sh in sl.shapes:
            if sh.name.startswith("marker-"):
                sh.left, sh.top = Emu(0), Emu(0)


def t_marker_text(p):             # qc T2
    for sl in screen_slides(p):
        for sh in sl.shapes:
            if sh.name.startswith("marker-"):
                sh.text_frame.paragraphs[0].runs[0].text = "1"


def t_wrong_image(p):             # qc T3
    sl = p.slides[2]
    pic = [sh for sh in sl.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE][0]
    l, t, w = pic.left, pic.top, pic.width
    pic._element.getparent().remove(pic._element)
    sl.shapes.add_picture(str(g.SCREENS / "SCR-02.png"), l, t, width=w)


def t_empty_info(p):              # qc T4
    for sl in screen_slides(p):
        for sh in sl.shapes:
            if sh.has_text_frame and sh.text_frame.text.split("\n")[0] in ("이벤트", "호출 API", "관련 FR"):
                tf = sh.text_frame
                for para in list(tf.paragraphs)[1:]:
                    para._p.getparent().remove(para._p)


def t_markers_offslide(p):        # qc T5
    for sl in screen_slides(p):
        for sh in sl.shapes:
            if sh.name.startswith("marker-"):
                sh.top = Emu(int(20 * 914400))


def t_marker_on_image(p):         # 새 규칙: 배지가 캡처를 가리면 FAIL
    for sh in p.slides[4].shapes:
        if sh.name == "marker-3":
            sh.left, sh.top = Inches(3.0), Inches(2.0)


def t_outline_shift(p):           # 테두리가 요소 좌표와 어긋남
    for sh in p.slides[3].shapes:
        if sh.name == "outline-4":
            sh.left = sh.left + Inches(0.5)


def t_drop_table(p):
    sl = p.slides[2]
    for sh in list(sl.shapes):
        if sh.has_table:
            sh._element.getparent().remove(sh._element)


def t_drop_marker(p):
    for sh in list(p.slides[4].shapes):
        if sh.name == "marker-3":
            sh._element.getparent().remove(sh._element)


def t_drop_slide(p):
    ids = p.slides._sldIdLst
    ids.remove(list(ids)[5])


def t_cover_no_version(p):
    for sh in p.slides[0].shapes:
        if sh.name == "cover-meta":
            sh.text_frame.paragraphs[0].runs[0].text = "문서"


def t_shared_lane(p):            # qc 재검수: 예전 배치처럼 세로 구간을 한 x(공용 차선)로 모으면 겹침으로 FAIL
    for sl in (p.slides[3], p.slides[4]):
        sh = {x.name: x for x in sl.shapes}
        v = [x for n, x in sh.items() if n.startswith("leader-") and n.endswith("-2")]
        side_x = {}
        for x in v:
            key = x.begin_x < g.IMG_LEFT                     # 왼쪽/오른쪽 묶음
            side_x.setdefault(key, x.begin_x)
            x.begin_x = x.end_x = side_x[key]


CASES = [
    ("Q1 배지 전부 (0,0)", t_markers_origin), ("Q2 배지 번호 전부 1", t_marker_text), ("Q3 SCR-01에 SCR-02 이미지", t_wrong_image),
    ("Q4 이벤트/API/FR 내용 비움", t_empty_info), ("Q5 배지 슬라이드 밖", t_markers_offslide),
    ("N1 배지를 캡처 위로(가림)", t_marker_on_image), ("N2 테두리 위치 어긋남", t_outline_shift),
    ("N3 표 삭제", t_drop_table), ("N4 배지 1개 삭제", t_drop_marker), ("N5 화면 슬라이드 삭제", t_drop_slide),
    ("N6 표지 버전·작성일 삭제", t_cover_no_version),
    ("N7 지시선 세로 구간을 공용 차선으로(겹침)", t_shared_lane),
]
NEED = {"N7 지시선 세로 구간을 공용 차선으로(겹침)": "지시선끼리 겹침"}   # FAIL 사유까지 확인할 사례


def verdict(path: Path, need: str | None = None) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            g.verify(path)
        except Exception as e:  # noqa: BLE001  — 검증기가 죽으면 그것도 결함으로 본다
            return f"예외 {e}"
    out = buf.getvalue()
    if "종합: PASS" in out:
        return "PASS"
    return "FAIL" if need is None or need in out else f"FAIL(사유 '{need}' 없음)"


def unit_overlap() -> list[tuple[str, bool, str]]:
    """leader_overlaps 단위 시험: 같은 x 세로 구간 포갬·같은 y 가로 포갬은 잡고, 엇갈림·끝점 맞닿음은 잡지 않는다."""
    I = 914400
    rows = []
    def case(name, leaders, want):
        got = len(g.leader_overlaps(leaders))
        rows.append((name, got == want, f"{got}건(기대 {want})"))
    case("U1 세로 공용 차선 포갬", {1: [((0, 0), (I, 0)), ((I, 0), (I, 2 * I))], 2: [((0, I), (I, I)), ((I, I), (I, 3 * I))]}, 1)
    case("U2 가로 포갬(같은 높이)", {1: [((0, I), (3 * I, I))], 2: [((2 * I, I), (5 * I, I))]}, 1)
    case("U3 엇갈림(교차)은 겹침 아님", {1: [((0, I), (3 * I, I))], 2: [((I, 0), (I, 3 * I))]}, 0)
    case("U4 끝점만 맞닿음", {1: [((0, I), (I, I))], 2: [((I, I), (2 * I, I))]}, 0)
    case("U5 차선 간격 0.03in 평행", {1: [((I, 0), (I, 2 * I))], 2: [((I + int(0.03 * I), 0), (I + int(0.03 * I), 2 * I))]}, 0)
    return rows


def main() -> int:
    ok = True
    print("| 사례 | 기대 | 결과 |\n|---|---|---|")
    base = verdict(g.OUT)
    print(f"| 원본 | PASS | {base} |")
    ok &= base == "PASS"
    with tempfile.TemporaryDirectory() as td:
        for name, fn in CASES:
            tmp = Path(td) / "t.pptx"
            shutil.copy(g.OUT, tmp)
            prs = Presentation(str(tmp))
            fn(prs)
            prs.save(str(tmp))
            v = verdict(tmp, NEED.get(name))
            print(f"| {name} | FAIL | {v} |")
            ok &= v == "FAIL"
    for name, good, val in unit_overlap():
        print(f"| {name} | {val.split('(기대 ')[1].rstrip(')')} | {val.split('(')[0]} |")
        ok &= good
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
