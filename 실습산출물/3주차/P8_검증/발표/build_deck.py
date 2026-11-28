# -*- coding: utf-8 -*-
"""W3-P8-02 발표 자료 빌더 (python-pptx 1.0.2).

사용법:  python build_deck.py
  - 같은 폴더의 W3-P8-02_발표대본_쉬운판.md 에서 '## 슬라이드 N' 절을 읽어 발표자 노트로 넣는다.
  - 결과: W3-P8-02_발표자료.pptx (16:9, 맑은 고딕)
  - 끝나면 다시 열어 장 수·제목을 출력하고, 노트 = 쉬운판 대본인지 비교하고,
    글상자·표 넘침(추정)과 같은 슬라이드 글상자·표끼리 겹침(사각형 교차)을 검사한다.
    하나라도 걸리면 종료 코드 1.
  - 겹침 검사는 좌표만 본다. 실제 화면은 PowerPoint 로 PNG 를 내보내 눈으로 확인한다(README).

숫자·문장의 근거는 retail-chatbot/실습산출물/3주차 의 설계서·ADR·검증 기록(README 참고).
Azure 배포 결과(2026-11-27, RUN_TS 2611272255) 반영판 + qc R7 [B] 반려 반영(당시 9장 제목 횟수 7 · R7 상자, 10장 반품 답 핵심 문장 빠짐, 8장 건너뜀 8개)
+ qc R8 [B] 반려 반영(10장 반품 답 "핵심 답(매장 반품 가능)은 빠짐" — 원인(보류) 단정 삭제, 9장 제목·상자 = QC_NOTE).
상태 문구는 STATUS 한 곳, 검수 상태(9장 제목 횟수·주황 상자)는 QC_NOTE 한 곳에서만 바꾼다.
배포 결과 숫자의 근거는 3주차/P7_배포/evidence/2611272255/ 와 W3-P8-01_검증.md §2b.
"""
import math
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
OUT = HERE / "W3-P8-02_발표자료.pptx"
SCRIPT_MD = HERE / "W3-P8-02_발표대본_쉬운판.md"

FONT = "Malgun Gothic"
STATUS = "배포 완료(3회차) · 수업 후 삭제 예정"
# 검수 상태(qc R8 B-R8-2) — 판정이 나올 때마다 여기 한 곳만 바꾼다: 9장 제목의 횟수 + 오른쪽 아래 주황 상자.
# 다음 판정에서 A 가 나오면 예: {"rounds": 9, "box": "R7·R8 B → R9 A (배포 결과판)"} (실제 결과로).
QC_NOTE = {"rounds": 9, "box": "R7·R8 B → R9 A (배포 결과판)"}
QC_TITLE = f"다른 사람이 {QC_NOTE['rounds']}번 채점했다"   # 직접 고치지 말 것 — QC_NOTE 에서 만든다
RESULT_TAG = "[배포 결과]"      # Azure 에서 실제로 잰 것
TODO_TAG = "[아직 안 한 것]"    # 재지 않은 것 = PASS 아님(R-6)

NAVY = RGBColor(0x1F, 0x2A, 0x44)
TEAL = RGBColor(0x0F, 0x76, 0x6E)
TEAL_LIGHT = RGBColor(0xE6, 0xF4, 0xF2)
ORANGE = RGBColor(0xB4, 0x53, 0x09)
ORANGE_LIGHT = RGBColor(0xFF, 0xF4, 0xE5)
GRAY = RGBColor(0x64, 0x74, 0x8B)
GRAY_LIGHT = RGBColor(0xF1, 0xF5, 0xF9)
LINE = RGBColor(0xCB, 0xD5, 0xE1)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x1E, 0x29, 0x3B)

SLIDE_W, SLIDE_H = 13.333, 7.5
FOOTER_Y = 7.0

# 넘침 검사용 기록: (슬라이드 번호, 이름, 상자 폭, 상자 높이, [(문장, pt)], 여백)
CHECKS = []
TABLE_CHECKS = []
# 겹침 검사용 기록: (슬라이드 번호, 이름, x, y, w, h) — 글상자·표의 사각형(인치)
BOXES = []


# ---------------------------------------------------------------- 노트(쉬운판 대본)
def load_notes():
    text = SCRIPT_MD.read_text(encoding="utf-8")
    notes = {}
    parts = re.split(r"^## 슬라이드 (\d+)[^\n]*\n", text, flags=re.M)
    # parts = [머리, 번호, 본문, 번호, 본문, ...]
    for i in range(1, len(parts), 2):
        n = int(parts[i])
        body = parts[i + 1].split("\n---")[0]
        body = re.sub(r"\*\*|`", "", body).strip()
        notes[n] = body
    return notes


# ---------------------------------------------------------------- 그리기 도우미
def no_word_split(para):
    # eaLnBrk=0: 한글 낱말을 글자 중간에서 자르지 않고 띄어쓰기에서 줄을 바꾼다
    para._p.get_or_add_pPr().set("eaLnBrk", "0")


def soften(shp, shape):
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = 0.07

def _font(run, size, bold=False, color=INK):
    f = run.font
    f.name = FONT
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = color
    # 동아시아 글꼴도 맑은 고딕으로
    rpr = run._r.get_or_add_rPr()
    rpr.set("lang", "ko-KR")
    rpr.set("altLang", "en-US")
    for tag in ("a:ea", "a:cs"):
        el = rpr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}" + tag.split(":")[1])
        if el is None:
            el = rpr.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}" + tag.split(":")[1], {})
            rpr.append(el)
        el.set("typeface", FONT)


def text_box(slide, sn, name, x, y, w, h, paras, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
             margin=0.08, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE):
    """paras: [(text, size, bold, color, space_after_pt, bullet)]"""
    if fill is None and line is None:
        shp = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    else:
        shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        if fill is not None:
            shp.fill.solid()
            shp.fill.fore_color.rgb = fill
        else:
            shp.fill.background()
        if line is not None:
            shp.line.color.rgb = line
            shp.line.width = Pt(1.25)
        else:
            shp.line.fill.background()
        shp.shadow.inherit = False
        soften(shp, shape)
    tf = shp.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, Inches(margin))
    tf.vertical_anchor = anchor
    check_lines = []
    for i, p in enumerate(paras):
        text, size, bold, color, space_after, bullet = (list(p) + [None] * 6)[:6]
        size = size or 20
        color = color or INK
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        no_word_split(para)
        para.space_after = Pt(space_after if space_after is not None else 6)
        shown = ("•  " + text) if bullet else text
        run = para.add_run()
        run.text = shown
        _font(run, size, bold, color)
        check_lines.append((shown, size, space_after if space_after is not None else 6))
    CHECKS.append((sn, name, w, h, check_lines, margin))
    BOXES.append((sn, name, x, y, w, h))
    return shp


def rect(slide, x, y, w, h, fill, line=None, shape=MSO_SHAPE.RECTANGLE):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
    shp.shadow.inherit = False
    soften(shp, shape)
    return shp


def table(slide, sn, name, x, y, w, col_w, rows, font=15, header_fill=NAVY, row_h=0.5,
          first_col_bold=True, max_bottom=FOOTER_Y - 0.1):
    nrows, ncols = len(rows), len(rows[0])
    gt = slide.shapes.add_table(nrows, ncols, Inches(x), Inches(y), Inches(w), Inches(row_h * nrows))
    tbl = gt.table
    tbl.first_row = True
    for j, cw in enumerate(col_w):
        tbl.columns[j].width = Inches(cw)
    for i in range(nrows):
        tbl.rows[i].height = Inches(row_h)
        for j in range(ncols):
            cell = tbl.cell(i, j)
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.04)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            para = tf.paragraphs[0]
            no_word_split(para)
            run = para.add_run()
            run.text = rows[i][j]
            if i == 0:
                _font(run, font, True, WHITE)
                cell.fill.solid()
                cell.fill.fore_color.rgb = header_fill
            else:
                bold = first_col_bold and j == 0
                color = INK
                if rows[i][j].startswith("PASS"):
                    color, bold = TEAL, True
                if "실측 전" in rows[i][j] or "미실행" in rows[i][j]:
                    color, bold = ORANGE, True
                _font(run, font, bold, color)
                cell.fill.solid()
                cell.fill.fore_color.rgb = GRAY_LIGHT if i % 2 == 0 else WHITE
    TABLE_CHECKS.append((sn, name, x, y, w, col_w, rows, font, row_h, max_bottom))
    return gt


def add_title(slide, sn, title, key=None):
    rect(slide, 0.5, 0.42, 0.09, 0.62, TEAL)
    text_box(slide, sn, "title", 0.7, 0.3, 12.1, 0.85, [(title, 30, True, NAVY, 0)], anchor=MSO_ANCHOR.MIDDLE)
    if key:
        text_box(slide, sn, "key", 0.7, 1.15, 12.1, 0.55, [(key, 19, True, TEAL, 0)], anchor=MSO_ANCHOR.MIDDLE)


def add_footer(slide, sn, total):
    text_box(slide, sn, "footer-l", 0.5, FOOTER_Y, 8.0, 0.35,
             [("W3-P8-02 · 리테일 챗봇 Azure 이전 · " + STATUS, 11, False, GRAY, 0)])
    text_box(slide, sn, "footer-r", 11.3, FOOTER_Y, 1.55, 0.35,
             [(f"{sn} / {total}", 11, False, GRAY, 0)], align=PP_ALIGN.RIGHT)


def tag(slide, sn, x, y, w, text, done=True):
    """done=True: [배포 결과](청록) / done=False: [아직 안 한 것](주황)"""
    label, color, fill = (RESULT_TAG, TEAL, TEAL_LIGHT) if done else (TODO_TAG, ORANGE, ORANGE_LIGHT)
    text_box(slide, sn, "result-tag" if done else "todo-tag", x, y, w, 0.5, [(label + " " + text, 15, True, color, 0)],
             fill=fill, line=color, anchor=MSO_ANCHOR.MIDDLE, margin=0.1,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)


def bullets(slide, sn, name, x, y, w, h, items, size=21, gap=10):
    return text_box(slide, sn, name, x, y, w, h, [(t, size, False, INK, gap, True) for t in items])


def stat(slide, sn, x, y, w, h, big, label, sub=None, color=TEAL, fill=TEAL_LIGHT):
    rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    paras = [(big, 40, True, color, 2), (label, 17, True, NAVY, 2)]
    if sub:
        paras.append((sub, 14, False, GRAY, 0))
    text_box(slide, sn, f"stat-{big}", x, y + 0.1, w, h - 0.2, paras, align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE)


# ---------------------------------------------------------------- 슬라이드
def build():
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    blank = prs.slide_layouts[6]
    notes = load_notes()
    TOTAL = 11
    slides = []

    def new(title_for_list):
        s = prs.slides.add_slide(blank)
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = WHITE
        slides.append((s, title_for_list))
        return s, len(slides)

    # 1 제목 ---------------------------------------------------------------
    s, n = new("리테일 챗봇, 내 컴퓨터에서 Azure로")
    rect(s, 0, 0, SLIDE_W, 7.5, NAVY)
    rect(s, 0.8, 2.0, 0.12, 2.1, TEAL)
    text_box(s, n, "title", 1.1, 1.85, 11.4, 1.3, [("리테일 챗봇, 내 컴퓨터에서 Azure로", 44, True, WHITE, 0)],
             anchor=MSO_ANCHOR.MIDDLE)
    text_box(s, n, "subtitle", 1.1, 3.15, 11.4, 1.0,
             [("3주차 과제 · 로컬 k3d MSA → Azure 이전 설계와 검증", 24, False, RGBColor(0xCB, 0xE7, 0xE3), 0)],
             anchor=MSO_ANCHOR.MIDDLE)
    text_box(s, n, "status", 1.1, 4.65, 7.6, 0.75, [(STATUS, 24, True, TEAL, 0)],
             fill=TEAL_LIGHT, line=TEAL, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "status-sub", 1.1, 5.55, 11.4, 0.9,
             [("Azure 실제 배포 · 스모크 시험 통과  |  챗봇 답변 품질은 아직 제한적", 18, False, WHITE, 0)])
    text_box(s, n, "date", 1.1, 6.55, 11.4, 0.45, [("2026-11-28 · retail-chatbot · Azure 배포 2026-11-27", 14, False, RGBColor(0x94, 0xA3, 0xB8), 0)])

    # 2 지금 구성 -----------------------------------------------------------
    s, n = new("지금 챗봇은 어디에 살고 있나")
    add_title(s, n, "지금 챗봇은 어디에 살고 있나", "내 PC 안 연습용 마을(k3d)에서 11개 부품이 나눠서 일한다 (MSA)")
    rect(s, 0.7, 1.9, 5.85, 4.55, GRAY_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "left-h", 0.95, 2.0, 5.4, 0.55, [("지금 있는 것", 21, True, NAVY, 0)])
    text_box(s, n, "left", 0.95, 2.6, 5.45, 3.75, [
        ("•  일하는 프로그램 6개", 20, True, INK, 0),
        ("화면 · 입구 · 대화 · 상품 · AI 진행 · 검색", 15, False, GRAY, 14),
        ("•  AI 창구 1개 (LiteLLM)", 20, True, INK, 0),
        ("내 PC 의 작은 AI 모델로 연결", 15, False, GRAY, 14),
        ("•  자료 창고 4개", 20, True, INK, 0),
        ("PostgreSQL · Elasticsearch · Qdrant · Neo4j", 15, False, GRAY, 0),
    ])
    rect(s, 6.8, 1.9, 5.85, 4.55, ORANGE_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "right-h", 7.05, 2.0, 5.4, 0.55, [("옮기는 이유", 21, True, ORANGE, 0)])
    text_box(s, n, "right", 7.05, 2.6, 5.45, 3.75, [
        ("•  창고 4개를 직접 관리", 20, True, INK, 0),
        ("백업 · 패치를 우리가 직접 해야 함", 15, False, GRAY, 14),
        ("•  비밀 값 4개", 20, True, INK, 0),
        ("설정 파일(.env)에 적혀 있음", 15, False, GRAY, 14),
        ("•  DB 계정 1개를 모두 같이 씀", 20, True, INK, 0),
        ("목표: 관리형으로 · 비밀 줄이기 · 권한 나누기", 15, True, ORANGE, 0),
    ])
    text_box(s, n, "version-note", 0.7, 6.5, 12.0, 0.45,
             [("버전 메모: 저장소 고정은 ES 8.15.3 · Qdrant 1.12.4 (지시문의 9.5.6 · 1.20.1 과 다름 — 기능 단위로 대응)", 13, False, GRAY, 0)])
    add_footer(s, n, TOTAL)

    # 3 대응표 ---------------------------------------------------------------
    s, n = new("무엇을 무엇으로 바꾸나")
    add_title(s, n, "무엇을 무엇으로 바꾸나", "창고 4개 → 2개, 비밀 4개 → 1개. 챗봇의 약속(API)은 그대로")
    table(s, n, "map", 0.7, 1.85, 11.95, [3.2, 5.05, 3.7], [
        ["지금 (내 PC)", "Azure", "쉬운 말"],
        ["k3d (k3s)", "AKS — Free 티어, 노드 2대", "연습 마을 → 관리되는 마을"],
        ["Elasticsearch + nori", "AI Search 텍스트 칸 (ko.lucene + 동의어)", "단어로 찾기"],
        ["Qdrant (벡터 1024)", "같은 AI Search 인덱스의 벡터 칸", "뜻으로 찾기 · 창고 2 → 1"],
        ["Neo4j", "PostgreSQL + AGE (같은 서버)", "관계도를 장부 안으로"],
        ["PostgreSQL 17.2", "Flexible Server 17 — Entra 인증만", "비밀번호 없는 장부"],
        ["Ollama (내 PC 모델)", "Azure OpenAI (LiteLLM 별칭 유지)", "AI 두뇌 교체"],
        [".env 비밀 4개", "Key Vault 비밀 1개", "금고 · 비밀 4 → 1"],
    ], font=16, row_h=0.54)
    text_box(s, n, "rollback", 0.7, 6.3, 11.95, 0.55,
             [("되돌리기 = 환경 변수 원복 (SEARCH_BACKEND · GRAPH_BACKEND) — 같은 프로그램이 양쪽에서 돈다", 16, True, TEAL, 0)],
             anchor=MSO_ANCHOR.MIDDLE)
    add_footer(s, n, TOTAL)

    # 4 검색 ------------------------------------------------------------------
    s, n = new("검색: 단어로 찾기 + 뜻으로 찾기")
    add_title(s, n, "검색: 단어로 찾기 + 뜻으로 찾기", "하이브리드 검색 — Azure AI Search 인덱스 1개로 합친다")
    bullets(s, n, "body", 0.7, 1.9, 7.4, 4.4, [
        "문서 1장에 단어 칸 + 뜻 칸, 한 번에 쓰기",
        "두 순위는 앱이 합침 (RRF) — 서버 합치기는 꺼 둠",
        "한국어 가위: nori 대신 ko.lucene + 동의어 12줄",
        "단어 지킴 규칙 14줄은 옮길 방법 없음 → 뜻 검색이 보완",
        "검색 시간 예산 4.5초 (도구 1번 5초 안)",
        "읽기 · 쓰기 · 설정 권한 분리, 키 인증 끔",
    ], size=19, gap=9)
    # 오른쪽 그림: 창고 2개 → 1개
    text_box(s, n, "es", 8.5, 2.0, 2.0, 0.9, [("Elasticsearch", 15, True, NAVY, 0), ("단어로 찾기", 13, False, GRAY, 0)],
             fill=GRAY_LIGHT, line=LINE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "qd", 10.7, 2.0, 2.0, 0.9, [("Qdrant", 15, True, NAVY, 0), ("뜻으로 찾기", 13, False, GRAY, 0)],
             fill=GRAY_LIGHT, line=LINE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    arrow = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(10.2), Inches(3.05), Inches(0.6), Inches(0.75))
    arrow.fill.solid()
    arrow.fill.fore_color.rgb = TEAL
    arrow.line.fill.background()
    text_box(s, n, "ais", 8.5, 3.95, 4.2, 1.35,
             [("Azure AI Search", 18, True, WHITE, 2), ("인덱스 kb-v1 하나", 15, False, WHITE, 2),
              ("단어 칸 + 벡터 칸(1024)", 13, False, WHITE, 0)],
             fill=TEAL, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    tag(s, n, 0.7, 6.35, 12.0, "Azure 에 77조각 색인 · 시험 질문에 3건 찾음 · 한국어 점수(Recall)는 아직 못 잼")
    add_footer(s, n, TOTAL)

    # 5 그래프 ----------------------------------------------------------------
    s, n = new("관계도: Neo4j 대신 PostgreSQL + AGE")
    add_title(s, n, "관계도: Neo4j 대신 PostgreSQL + AGE", "평가 기준을 먼저 정하고, 내 PC 실측으로 통과해서 채택")
    table(s, n, "eval", 0.7, 1.85, 8.3, [2.6, 3.4, 2.3], [
        ["평가 기준", "통과선", "결과"],
        ["G1 같은 답", "정답과 100% 일치 (날짜 3 × 틀 4)", "PASS"],
        ["G2 두 번 넣어도 같음", "노드 · 관계 수 동일", "PASS"],
        ["G3 속도 (p95)", "4초 미만 (목표 0.1초)", "PASS (내 PC)"],
        ["G6 추가 서버", "0대", "PASS · 0대"],
        ["G5 관리형 운영", "백업 · 패치 · Entra", "Entra 확인 · 백업 미확인"],
    ], font=15, row_h=0.6)
    text_box(s, n, "p95", 9.3, 1.85, 3.35, 3.6,
             [("p95 (밀리초)", 17, True, NAVY, 8),
              ("상품 프로모션  1.40", 15, False, INK, 4),
              ("카테고리 프로모션  2.18", 15, False, INK, 4),
              ("함께 구매  8.26", 15, True, TEAL, 4),
              ("브랜드 매장  1.30", 15, False, INK, 8),
              ("기준 4초 = 4000ms", 14, False, GRAY, 0)],
             fill=TEAL_LIGHT, anchor=MSO_ANCHOR.MIDDLE, margin=0.18, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "note", 0.7, 5.6, 8.3, 0.75,
             [("Neo4j 문법 일부(CALL{} · 날짜 함수)가 AGE 에 없어 질문 틀 4개를 다시 씀", 15, False, INK, 0)])
    tag(s, n, 0.7, 6.35, 12.0, "Azure 에 관계 154개 적재 · 시험 질문에 사실 2건 · Azure 속도는 아직 못 잼")
    add_footer(s, n, TOTAL)

    # 6 ID ----------------------------------------------------------------------
    s, n = new("출입증과 열쇠: 방향별 ID")
    add_title(s, n, "출입증과 열쇠: 방향별 ID", "출입증은 서비스마다 따로, 열쇠 복사본(키·비밀번호)은 없앤다")
    table(s, n, "id", 0.7, 1.85, 8.6, [3.1, 2.9, 2.6], [
        ["누가 → 누구를", "출입증 종류", "예"],
        ["앱 → 검색 · DB · AI · 금고", "워크로드 ID (서비스별)", "검색=읽기, 색인=쓰기"],
        ["서버(노드) → 이미지 창고", "관리 ID (kubelet)", "꺼내기(AcrPull)만"],
        ["AKS → 네트워크", "관리 ID (사용자 할당)", "만들기 전에 권한"],
        ["GitHub → Azure", "OIDC 페더레이션", "비밀 없음"],
        ["사람 → Azure", "Entra + RBAC", "로컬 계정 끔"],
    ], font=15, row_h=0.62)
    stat(s, n, 9.6, 1.85, 3.05, 1.45, "4 → 1", "비밀 값")
    stat(s, n, 9.6, 3.45, 3.05, 1.45, "1 → 4", "DB 계정 (서비스별)")
    stat(s, n, 9.6, 5.05, 3.05, 1.45, "0", "켜 둔 키 · 비밀번호 인증", color=ORANGE, fill=ORANGE_LIGHT)
    text_box(s, n, "why", 0.7, 5.75, 8.6, 0.8,
             [("읽기와 쓰기를 나눈 이유: 검색 쪽이 뚫려도 자료를 지우거나 망가뜨리지 못하게", 15, True, TEAL, 0)],
             anchor=MSO_ANCHOR.MIDDLE)
    add_footer(s, n, TOTAL)

    # 7 과금 ------------------------------------------------------------------
    s, n = new("돈이 새지 않게 3겹")
    add_title(s, n, "돈이 새지 않게 3겹", "클라우드는 켜 둔 시간만큼 돈이 나간다")
    cards = [
        ("1", "지출 한도 점검", "막는다", "크레딧을 다 쓰면 멈추는 설정(spendingLimit=On)이 아니면 배포 시작 전에 중단"),
        ("2", "예산 알림", "알린다", "예산 50% · 80% · 100%, 그리고 100% 초과 예상 때 메일"),
        ("3", "정리 기한", "치운다", "수업 제출(11/28) 직후 통째로 삭제 (teardown)"),
    ]
    for i, (num, head, verb, body) in enumerate(cards):
        x = 0.7 + i * 4.05
        rect(s, x, 1.95, 3.8, 3.3, GRAY_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
        text_box(s, n, f"card{num}-h", x + 0.2, 2.1, 3.4, 1.05,
                 [(f"{num}. {head}", 24, True, NAVY, 2), (verb, 18, True, TEAL if i else ORANGE, 0)])
        text_box(s, n, f"card{num}-b", x + 0.2, 3.25, 3.4, 1.9, [(body, 19, False, INK, 0)])
    text_box(s, n, "grade", 0.7, 5.5, 12.0, 0.5,
             [("실습 등급: AKS Free · PostgreSQL D2ds_v4 (B1ms 는 이 구독에서 품절) · AI Search Basic — SLA 없음", 15, False, GRAY, 0)])
    tag(s, n, 0.7, 6.3, 12.0, "지출 한도 On 확인 · 추정 약 700원/시간 · 수업 후 삭제는 아직 안 함")
    add_footer(s, n, TOTAL)

    # 8 검증 숫자 -------------------------------------------------------------
    s, n = new("시험 결과 숫자")
    add_title(s, n, "시험 결과 숫자", "내 PC 시험 (R5, RUN_TS 2611271837) + Azure 실제 배포 (2611272255)")
    stat(s, n, 0.7, 1.9, 3.25, 2.3, "112", "검색 서비스 시험", "AI Search 17 · AGE 16 · 기존 79")
    stat(s, n, 4.05, 1.9, 2.8, 2.3, "14", "인프라 규칙 시험", "키 인증 끔 · 최소 권한")
    stat(s, n, 6.95, 1.9, 2.8, 2.3, "68+61", "Spring 2종 시험", "상품 68 · 대화 61")
    stat(s, n, 9.85, 1.9, 2.8, 2.3, "7/7", "배포 리허설", "내 PC k3d 에서 실행")
    bullets(s, n, "meaning", 0.7, 4.45, 12.0, 1.75, [
        "기존 시험 79개 모두 통과 = 이사 준비 중 원래 기능을 망가뜨리지 않음",
        "리허설: DB 첫 설정(6단계) · 마지막 점검(10단계)을 내 PC 에서 실제로 돌림",
        "Bicep(인프라 코드) 문법 검사(컴파일) 통과 · 스크립트 문법 오류 0",
        "AI 진행(agent) 시험 127개 통과 (8개 건너뜀) — '문장 반복' 시험 4개 포함",
    ], size=17, gap=6)
    tag(s, n, 0.7, 6.3, 12.0, "미리 보기(what-if) 38개 생성 · 0개 삭제 · Azure 스모크 시험 통과")
    add_footer(s, n, TOTAL)

    # 9 검수 -------------------------------------------------------------------
    s, n = new(QC_TITLE)
    add_title(s, n, QC_TITLE, "만든 사람이 스스로 합격을 주지 않는다 — 독립 검수관(qc-chief)")
    # 다섯 줄(R1~R5)이 1.9in~6.2in 안에 들어가게: 높이 0.75 · 간격 0.88 (마지막 줄 아래 끝 6.17in)
    steps = [("R1", "등급 B", "차단 6 · 중대 12"), ("R2", "등급 B", "새 차단 2"),
             ("R3", "등급 B", "기술 차단 0"), ("R4", "등급 B", "증적 보강"),
             ("R5·6", "[A] A · [B] A", "R5 이사 작업 통과 · R6 발표 자료 통과")]
    for i, (r, g, d) in enumerate(steps):
        y = 1.9 + i * 0.88
        last = i == len(steps) - 1
        text_box(s, n, f"{r}-badge", 0.7, y, 1.0, 0.75, [(r, 20, True, WHITE, 0)],
                 fill=TEAL if last else NAVY, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
                 shape=MSO_SHAPE.ROUNDED_RECTANGLE)
        text_box(s, n, f"{r}-text", 1.85, y, 3.65, 0.75,
                 [(g, 18, True, TEAL if last else NAVY, 0),
                  (d, 14, False, GRAY, 0)], anchor=MSO_ANCHOR.MIDDLE, margin=0.04)
    rect(s, 5.75, 1.9, 6.9, 3.4, TEAL_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "bugs-h", 6.0, 2.0, 6.4, 0.6, [("실제로 잡은 결함 3개", 22, True, TEAL, 0)])
    text_box(s, n, "bugs", 6.0, 2.65, 6.45, 2.55, [
        ("1. AGE 함수에 넣는 값의 종류가 틀림 (cstring)", 18, True, NAVY, 0),
        ("진짜 DB 로 시험해서 찾음", 15, False, GRAY, 14),
        ("2. 배포 6단계 명령이 PowerShell 에서 두 조각", 18, True, NAVY, 0),
        ("검수관이 실행해 재현 · 돈이 나가기 시작한 뒤 단계", 15, False, GRAY, 14),
        ("3. 점검 프로그램이 시작도 못 함 (설명 글 속 특수 글자)", 18, True, NAVY, 0),
        ("리허설에서 찾음", 15, False, GRAY, 0),
    ])
    text_box(s, n, "punch", 5.75, 5.42, 6.9, 0.5,
             [("세 가지 모두 Azure 에 올리기 전에 발견", 18, True, TEAL, 0)],
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    # qc R7·R8: R1~R5·6 줄 배치는 그대로 두고, 그 뒤 채점 결과를 오른쪽 아래 한 줄로 덧붙인다(글자는 맨 위 QC_NOTE)
    text_box(s, n, "qc-note", 5.75, 6.1, 6.9, 0.5,
             [(QC_NOTE["box"], 16, True, ORANGE, 0)],
             fill=ORANGE_LIGHT, line=ORANGE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    add_footer(s, n, TOTAL)

    # 10 배포 상태 ------------------------------------------------------------
    s, n = new("지금 상태, 정직하게")
    add_title(s, n, "지금 상태, 정직하게")
    text_box(s, n, "status", 0.7, 1.25, 12.0, 0.85, [(STATUS, 28, True, TEAL, 0)],
             fill=TEAL_LIGHT, line=TEAL, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
             shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    bullets(s, n, "facts", 0.7, 2.3, 12.0, 1.75, [
        "3번째에 성공: ① DB 크기 품절 ② 내 PC Docker 멈춤 ③ CPU 자리 부족(Pending)",
        "스모크 시험 통과 · 77조각 색인 · 관계 154개 · 비밀번호 없이 DB 연결",
        "챗봇: 반품 질문에 근거 5개 · 추천 카드 3개 — 핵심 답(매장 반품 가능)은 빠짐",
    ], size=18, gap=8)
    flow = ["M1\n미리 보기", "M2\n한도·생성", "M3\n이미지", "M4\nDB 설정",
            "M5\n배포", "M6\n색인", "M7\n점검", "M8\n20문항 비교"]
    fy = 4.15
    for i, f in enumerate(flow):
        x = 0.7 + i * 1.5
        head, sub = f.split("\n")
        done = i < 7                      # M1~M7 실행, M8 미실행
        shp = s.shapes.add_shape(MSO_SHAPE.CHEVRON if i else MSO_SHAPE.PENTAGON,
                                 Inches(x), Inches(fy), Inches(1.45), Inches(1.1))
        shp.fill.solid()
        shp.fill.fore_color.rgb = TEAL if done else RGBColor(0x94, 0xA3, 0xB8)
        shp.line.fill.background()
        shp.shadow.inherit = False
        shp.adjustments[0] = 0.28
        text_box(s, n, f"flow{i}", x + (0.3 if i else 0.08), fy + 0.12, 1.0, 0.86,
                 [(head, 17, True, WHITE, 0), (sub, 12, False, WHITE, 0)],
                 align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margin=0.0)
    text_box(s, n, "flow-note", 0.7, 5.45, 12.0, 0.45,
             [("청록 M1~M7 = 실행함 · 회색 M8 = 안 함  |  공개 주소 http://20.196.227.246/ (수업 후 삭제)", 15, False, INK, 0)])
    tag(s, n, 0.7, 6.3, 12.0, "20문항 품질 비교 · 한국어 검색 점수 · Azure 속도 · 수업 후 삭제(teardown)", done=False)
    add_footer(s, n, TOTAL)

    # 11 배운 점 --------------------------------------------------------------
    s, n = new("배운 점과 다음 단계")
    add_title(s, n, "배운 점과 다음 단계")
    rect(s, 0.7, 1.45, 5.85, 4.3, GRAY_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "learn-h", 0.95, 1.6, 5.4, 0.6, [("배운 점", 24, True, NAVY, 0)])
    text_box(s, n, "learn", 0.95, 2.3, 5.45, 3.35, [
        ("•  시험 통과 ≠ 실제로 돌아감", 20, True, INK, 0),
        ("Azure 에서 결함 2개 더 찾음 (순위 빈칸 · 문장 반복)", 16, False, GRAY, 14),
        ("•  재지 않은 것은 PASS 가 아니다", 20, True, INK, 0),
        ("품질 비교 · 검색 점수는 아직 '안 함'으로 적는다", 16, False, GRAY, 14),
        ("•  출입증은 서비스마다 따로", 20, True, INK, 0),
        ("비밀번호 없이 DB · 검색 연결을 실제로 확인", 16, False, GRAY, 0),
    ])
    rect(s, 6.8, 1.45, 5.85, 4.3, TEAL_LIGHT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text_box(s, n, "next-h", 7.05, 1.6, 5.4, 0.6, [("다음 단계", 24, True, TEAL, 0)])
    bullets(s, n, "next", 7.05, 2.3, 5.45, 3.35, [
        "수업 직후 통째로 삭제",
        "2주차 20문항으로 품질 비교",
        "띄어쓰기 · 보류 문장 줄이기",
        "사설 연결 · 남은 비밀 1 → 0",
    ], size=20, gap=14)
    text_box(s, n, "thanks", 0.7, 6.05, 12.0, 0.65, [("감사합니다", 26, True, NAVY, 0)], align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE)
    add_footer(s, n, TOTAL)

    assert len(slides) == TOTAL, len(slides)
    for i, (sl, _) in enumerate(slides, start=1):
        sl.notes_slide.notes_text_frame.text = notes.get(i, "")
    prs.save(OUT)
    return [t for _, t in slides], notes


# ---------------------------------------------------------------- 넘침 검사(추정)
def _char_w(ch, pt):
    o = ord(ch)
    if 0xAC00 <= o <= 0xD7A3 or 0x3130 <= o <= 0x318F or 0x4E00 <= o <= 0x9FFF:
        k = 0.98
    elif ch in "·•→≠×":
        k = 0.9
    elif ch == " ":
        k = 0.3
    elif ch.isupper() or ch.isdigit():
        k = 0.62
    elif ch.isalpha():
        k = 0.52
    else:
        k = 0.4
    return k * pt / 72.0


def _lines(text, pt, width_in):
    total = 0
    for seg in text.split("\n"):
        w = sum(_char_w(c, pt) for c in seg)
        total += max(1, math.ceil(w / max(width_in, 0.1)))
    return total


def check_overflow():
    problems = []
    for sn, name, w, h, lines, margin in CHECKS:
        inner_w = w - 2 * margin - 0.05
        need = 0.0
        for text, pt, space_after in lines:
            need += _lines(text, pt, inner_w) * pt * 1.2 / 72.0 + space_after / 72.0
        avail = h - 2 * margin
        if need > avail + 0.02:
            problems.append(f"슬라이드 {sn} '{name}': 필요 {need:.2f}in > 상자 {avail:.2f}in")
    for sn, name, x, y, w, col_w, rows, pt, row_h, max_bottom in TABLE_CHECKS:
        total = _table_height(col_w, rows, pt, row_h)
        if y + total > max_bottom:
            problems.append(f"슬라이드 {sn} 표 '{name}': 아래 끝 {y + total:.2f}in > 허용 {max_bottom:.2f}in")
    return problems


def _table_height(col_w, rows, pt, row_h):
    total = 0.0
    for row in rows:
        hmax = row_h
        for text, cw in zip(row, col_w):
            need = _lines(text, pt, cw - 0.2) * pt * 1.2 / 72.0 + 0.1
            hmax = max(hmax, need)
        total += hmax
    return total


EPS = 0.005  # 인치. 모서리가 딱 맞닿는 것(겹친 넓이 0)은 겹침이 아니다


def check_overlap():
    """같은 슬라이드의 글상자·표 사각형끼리 교차하면 실패. 슬라이드 밖으로 나가도 실패.
    (도형 위 글상자처럼 '배경 도형 + 글'은 도형이 글상자가 아니므로 대상이 아니다)"""
    rects = list(BOXES)
    for sn, name, x, y, w, col_w, rows, pt, row_h, _ in TABLE_CHECKS:
        rects.append((sn, "표:" + name, x, y, w, _table_height(col_w, rows, pt, row_h)))
    problems = []
    by_slide = {}
    for r in rects:
        by_slide.setdefault(r[0], []).append(r)
    for sn in sorted(by_slide):
        items = by_slide[sn]
        for _, name, x, y, w, h in items:
            if x < -EPS or y < -EPS or x + w > SLIDE_W + EPS or y + h > SLIDE_H + EPS:
                problems.append(f"슬라이드 {sn} '{name}': 슬라이드 밖으로 나감")
        for i in range(len(items)):
            _, n1, x1, y1, w1, h1 = items[i]
            for j in range(i + 1, len(items)):
                _, n2, x2, y2, w2, h2 = items[j]
                ox = min(x1 + w1, x2 + w2) - max(x1, x2)
                oy = min(y1 + h1, y2 + h2) - max(y1, y2)
                if ox > EPS and oy > EPS:
                    problems.append(f"슬라이드 {sn} '{n1}' ↔ '{n2}': 가로 {ox:.2f}in × 세로 {oy:.2f}in 겹침")
    return problems, len(rects)


def verify(expected_titles, notes):
    prs = Presentation(OUT)
    print(f"파일: {OUT.name}")
    print(f"슬라이드 수: {len(prs.slides)}  (16:9 = {prs.slide_width == Inches(SLIDE_W)})")
    for i, sl in enumerate(prs.slides, start=1):
        title = None
        for shp in sl.shapes:
            if shp.has_text_frame and shp.text_frame.text.strip():
                title = shp.text_frame.text.strip()
                break
        has_notes = bool(sl.has_notes_slide and sl.notes_slide.notes_text_frame.text.strip())
        print(f"  {i:2d}. {expected_titles[i - 1]}  | 첫 글상자='{title}' | 노트={'있음' if has_notes else '없음'}")
    missing = [i for i in range(1, len(prs.slides) + 1) if i not in notes]
    # 노트 = 쉬운판 '## 슬라이드 N' 본문(다시 연 파일에서 읽어 비교)
    differ = [i for i, sl in enumerate(prs.slides, start=1)
              if sl.notes_slide.notes_text_frame.text.strip() != notes.get(i, "").strip()]
    probs = check_overflow()
    overlaps, nrect = check_overlap()
    if missing:
        print("노트 없는 슬라이드:", missing)
    if differ:
        print("노트가 쉬운판과 다른 슬라이드:", differ)
    else:
        print(f"노트 = 쉬운판 대본: {len(prs.slides)}장 모두 같음")
    if probs:
        print("넘침 의심:")
        for p in probs:
            print("  -", p)
    else:
        print("넘침 검사(추정): 문제 없음")
    if overlaps:
        print(f"겹침 검사: 실패 {len(overlaps)}건 (글상자·표 {nrect}개)")
        for p in overlaps:
            print("  -", p)
    else:
        print(f"겹침 검사: 문제 없음 (글상자·표 {nrect}개, 같은 슬라이드끼리 사각형 교차 0)")
    return not probs and not missing and not differ and not overlaps


if __name__ == "__main__":
    titles, notes = build()
    ok = verify(titles, notes)
    sys.exit(0 if ok else 1)
