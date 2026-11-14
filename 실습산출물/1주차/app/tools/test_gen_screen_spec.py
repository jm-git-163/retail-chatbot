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


CASES = [
    ("Q1 배지 전부 (0,0)", t_markers_origin), ("Q2 배지 번호 전부 1", t_marker_text), ("Q3 SCR-01에 SCR-02 이미지", t_wrong_image),
    ("Q4 이벤트/API/FR 내용 비움", t_empty_info), ("Q5 배지 슬라이드 밖", t_markers_offslide),
    ("N1 배지를 캡처 위로(가림)", t_marker_on_image), ("N2 테두리 위치 어긋남", t_outline_shift),
    ("N3 표 삭제", t_drop_table), ("N4 배지 1개 삭제", t_drop_marker), ("N5 화면 슬라이드 삭제", t_drop_slide),
    ("N6 표지 버전·작성일 삭제", t_cover_no_version),
]


def verdict(path: Path) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            g.verify(path)
        except Exception as e:  # noqa: BLE001  — 검증기가 죽으면 그것도 결함으로 본다
            return f"예외 {e}"
    return "PASS" if "종합: PASS" in buf.getvalue() else "FAIL"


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
            v = verdict(tmp)
            print(f"| {name} | FAIL | {v} |")
            ok &= v == "FAIL"
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
