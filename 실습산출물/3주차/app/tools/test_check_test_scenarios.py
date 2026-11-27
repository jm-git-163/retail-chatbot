"""check_test_scenarios.py 음성 시험 — 입력 사본을 규칙마다 변조해 해당 검사가 FAIL 하는지 확인한다.

사용 (산출물 루트 실습산출물/1주차 에서): python app/tools/test_check_test_scenarios.py
종료 코드: 0 = 원본 PASS + 모든 변조가 기대한 검사에서 FAIL + 동기화 멱등·줄끝 유지, 1 = 그 외
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_test_scenarios as cts  # noqa: E402

DOC, REQ, SCR = "doc.md", "req.md", "screens.json"
GAP_HEAD = "| AC ID | 우선순위 | 구분 | 사유 | 담당 |\n|---|---|---|---|---|\n"


def _rw(root: Path, name: str, fn) -> None:
    p = root / name
    t = p.read_bytes().decode("utf-8")
    new = fn(t)
    assert new != t, f"변조 없음: {name}"
    p.write_bytes(new.encode("utf-8"))


def sub(name, old, new, count=1):
    def f(root):
        def g(t):
            assert old in t, f"변조 대상 없음: {name}: {old[:60]}"
            return t.replace(old, new, count)
        _rw(root, name, g)
    return f


def in_block(sid, old, new):
    """시나리오 sid 의 블록 안에서만 old → new (1회)."""
    def f(root):
        def g(t):
            i = t.index(f"#### {sid} ")
            j = t.find("\n#### ", i + 1)
            j = len(t) if j < 0 else j
            blk = t[i:j]
            assert old in blk, f"{sid} 블록에 없음: {old[:60]}"
            return t[:i] + blk.replace(old, new, 1) + t[j:]
        _rw(root, DOC, g)
    return f


def drop_line(name, startswith):
    def f(root):
        def g(t):
            lines = t.split("\n")
            k = [i for i, l in enumerate(lines) if l.startswith(startswith)]
            assert k, f"줄 없음: {startswith}"
            del lines[k[0]]
            return "\n".join(lines)
        _rw(root, name, g)
    return f


CASES = [
    # (이름, 기대 FAIL 검사 접두사, 변조 목록)
    ("N01 ID 그룹 S5", "T1", [sub(DOC, "#### TS-S1-03 ", "#### TS-S5-03 ")]),
    ("N02 ID 번호 1자리", "T1", [sub(DOC, "#### TS-CM-05 ", "#### TS-CM-5 ")]),
    ("N03 본문이 없는 시나리오 참조", "T1", [sub(DOC, "TS-CM-02·TS-CM-10 에서 확인", "TS-CM-99 에서 확인")]),
    ("N04 ID 중복", "T2", [sub(DOC, "#### TS-S1-04 ", "#### TS-S1-03 ")]),
    ("N05 층 값 오류", "T3", [in_block("TS-S1-03", "| 층 | 통합 |", "| 층 | 시스템 |")]),
    ("N06 목적 행 삭제", "T3", [in_block("TS-S2-02", "| 목적 | ", "| 목표 | ")]),
    ("N07 단계 번호 건너뜀", "T3", [in_block("TS-S1-01", "| 03 | 완료 대기", "| 05 | 완료 대기")]),
    ("N08 E2E 단계 표 열 이름", "T3", [in_block("TS-S2-01", "| 단계 | 조작 | data-testid |", "| 단계 | 조작 | testid |")]),
    ("N09 기대 결과 비움", "T3", [in_block("TS-CM-23", "| 01 | 컨트롤러 매핑 목록 | HTTP 메서드가 모두 GET |", "| 01 | 컨트롤러 매핑 목록 |  |")]),
    ("N10 정본에 없는 AC", "T4", [in_block("TS-S1-03", "| 관련 AC | AC-FR01-1 |", "| 관련 AC | AC-FR01-1, AC-FR99-1 |")]),
    ("N11 정본에 없는 NFR", "T4", [in_block("TS-CM-25", "| 관련 NFR | NFR-01 |", "| 관련 NFR | NFR-11 |")]),
    ("N12 관련 AC 비움", "T4", [in_block("TS-CM-23", "| 관련 AC | AC-FR18-1, AC-FR18-2 |", "| 관련 AC | — |")]),
    ("N13 Must AC(AC-FR07-3, 매핑 1건) 매핑 제거", "T5", [in_block("TS-S3-01", "| 관련 AC | AC-FR07-1, AC-FR07-2, AC-FR07-3, AC-FR13-2, AC-FR14-1 |", "| 관련 AC | AC-FR07-1, AC-FR07-2, AC-FR13-2, AC-FR14-1 |")]),
    ("N14 커버리지 표 행 변조", "T6", [sub(DOC, "| AC-FR18-2 | FR-18 | Should | TS-CM-11, TS-CM-23 | 2 |", "| AC-FR18-2 | FR-18 | Should | TS-CM-11 | 1 |")]),
    ("N15 매핑된 AC 를 미매핑 표에 기재", "T6", [sub(DOC, GAP_HEAD, GAP_HEAD + "| AC-FR01-1 | Must | 미매핑 | 시험 | 시험 |\n")]),
    ("N16 S3 E2E 를 통합으로(S3 E2E 0)", "T7", [in_block("TS-S3-01", "| 층 | E2E |", "| 층 | 통합 |")]),
    ("N17 캡처 단계 번호 불일치", "T8", [sub(DOC, "`TS-S1-01_03_추천카드.png`", "`TS-S1-01_04_추천카드.png`")]),
    ("N18 캡처 시나리오 ID 불일치", "T8", [sub(DOC, "`TS-S2-01_02_할인안내.png`", "`TS-S2-02_02_할인안내.png`")]),
    ("N19 캡처 확장자 jpg", "T8", [sub(DOC, "`TS-S3-01_03_조항원문.png`", "`TS-S3-01_03_조항원문.jpg`")]),
    ("N20 캡처 설명에 공백", "T8", [sub(DOC, "`TS-CM-02_01_대화목록.png`", "`TS-CM-02_01_대화 목록.png`")]),
    ("N21 screen_spec 에 없는 testid", "T9", [in_block("TS-S1-01", "| `msg-text`, `product-cards`, `chat-send` |", "| `msg-text`, `product-card-list`, `chat-send` |")]),
    ("N22 E2E 단계 testid 비움", "T9", [in_block("TS-S4-02", "| `studio-product`, `studio-channel`, `studio-length` |", "| 없음 |")]),
    ("N23 screen_spec 에서 feedback testid 삭제", "T9", [sub(SCR, '"testid": "feedback",', '"testid": "feedback-x",')]),
    ("N24 정본 테스트ID 칸 누락", "T10", [sub(REQ, "| TS-CM-05, TS-CM-09, TS-CM-15 |", "| TS-CM-05, TS-CM-09 |")]),
    ("N25 정본 테스트ID 칸에 엉뚱한 ID", "T10", [sub(REQ, "| TS-S1-01, TS-CM-21 |", "| TS-S1-01, TS-CM-21, TS-CM-01 |")]),
    ("N26 정본 테스트ID 열 이름 변경", "T10", [sub(REQ, "| retrieval-service | 테스트ID |", "| retrieval-service | 비고 |")]),
    ("N27 NFR-09 행 삭제", "T11", [drop_line(DOC, "| NFR-09 |")]),
    ("N28 NFR 측정 시나리오 불일치", "T11", [sub(DOC, "| NFR-01 | TS-CM-25 | W1-P7-01 |", "| NFR-01 | TS-CM-24 | W1-P7-01 |")]),
    ("N29 미매핑 NFR 비고 비움", "T11", [sub(DOC, "| NFR-10 | — | W1-P6-01 | 빌드 파일·매니페스트 정규식 검사(`latest`·`^`·`~`·`>=`)라 빌드 과제 몫 |",
                                         "| NFR-10 | — | W1-P6-01 |  |")]),
    ("N30 요약 표 수치 변조", "T12", [sub(DOC, "| E2E | 2 | 1 | 1 | 3 | 3 | 10 |", "| E2E | 2 | 1 | 1 | 3 | 3 | 11 |")]),
    ("N31 목록 표 제목 변조", "T12", [sub(DOC, "| TS-S1-02 | 조건 불일치 → 없음 안내·완화 제안 |", "| TS-S1-02 | 조건 불일치 |")]),
    # 개정 2 추가 규칙
    ("N32 목적 TBD", "T3", [in_block("TS-S2-03", "| 목적 | `/search/graph` 가", "| 목적 | TBD |\n| 메모 | `/search/graph` 가")]),
    ("N33 기대 결과 —", "T3", [in_block("TS-S4-06", "| 30자 통과, 31자 `held_units`(C-4) |", "| — |")]),
    ("N34 E2E 조작 칸 비움", "T3", [in_block("TS-S3-01", "| 03 | `citation-list` 의 첫 칩에 마우스 올리기 |", "| 03 |  |")]),
    ("N35 전제 -", "T3", [in_block("TS-CM-06", "| 전제 | 테스트용 LiteLLM 설정", "| 전제 | - |\n| 메모 | 테스트용 LiteLLM 설정")]),
    ("N36 E2E 실행 단계 W1-P5-02", "T13", [in_block("TS-S1-02", "| 실행 단계 | W1-P8-01 |", "| 실행 단계 | W1-P5-02 |")]),
    ("N37 단위 실행 단계 W1-P5-02", "T13", [in_block("TS-S1-05", "| 실행 단계 | W1-P4-04 |", "| 실행 단계 | W1-P5-02 |")]),
    ("N38 통합 실행 단계 W1-P8-01", "T13", [in_block("TS-S2-02", "| 실행 단계 | W1-P5-02 |", "| 실행 단계 | W1-P8-01 |")]),
    ("N39 정본 전체 LF 변환(검수관 M9)", "T14", [lambda root: _rw(root, REQ, lambda t: t.replace("\r\n", "\n"))]),
    ("N40 정본 한 줄만 LF", "T14", [lambda root: _rw(root, REQ, lambda t: t.replace("## 6. 용어집\r\n", "## 6. 용어집\n", 1))]),
    ("N41 screen_spec 밖 웹 코드 testid(retry-button)", "T9", [in_block("TS-CM-27", "| `chat-send`, `role=alert`, `role=button[name=\"다시 시도\"]`, `feedback`, `product-cards` |",
                                                                  "| `chat-send`, `stream-error`, `retry-button`, `feedback`, `product-cards` |")]),
    ("N42 역할 로케이터 형식 오류", "T9", [in_block("TS-CM-27", "| `role=button[name=\"다시 시도\"]`, `msg-text`,", "| `role=Button[name=다시 시도]`, `msg-text`,")]),
    ("N43 §4.2 구분 값 오류", "T6", [sub(DOC, "| AC-FR12-2 | Must | 부분 검증 |", "| AC-FR12-2 | Must | 일부 |")]),
    ("N44 §4.2 담당 비움", "T6", [sub(DOC, "| W1-P4-04(세트 작성·TBD-13) → W1-P5-02(측정) |", "| — |")]),
    ("N45 §4.2 우선순위 불일치", "T6", [sub(DOC, "| AC-FR12-2 | Must | 부분 검증 |", "| AC-FR12-2 | Should | 부분 검증 |")]),
    ("N46 부분 검증 행 삭제(요약·커버리지 표와 불일치)", "T12", [drop_line(DOC, "| AC-FR12-2 | Must | 부분 검증 |")]),
]


def setup(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cts.DEFAULT_DOC, tmp / DOC)
    shutil.copyfile(cts.DEFAULT_REQ, tmp / REQ)
    shutil.copyfile(cts.DEFAULT_SCREENS, tmp / SCR)
    return tmp


def run(root: Path):
    C, _ = cts.run(root / DOC, root / REQ, root / SCR)
    return C


def main() -> int:
    rows, ok_all = [], True
    with tempfile.TemporaryDirectory() as td:
        base = setup(Path(td) / "base")
        C = run(base)
        base_ok = all(c[2] for c in C)
        rows.append(("P1 원본 사본", "전 검사 PASS", "PASS" if base_ok else "FAIL", ", ".join(c[0] for c in C if not c[2]) or "-"))
        ok_all &= base_ok
        # P2 동기화 멱등·줄끝 유지
        before = {n: (base / n).read_bytes() for n in (DOC, REQ)}
        cts.sync(base / DOC, base / REQ)
        after = {n: (base / n).read_bytes() for n in (DOC, REQ)}
        req_b = after[REQ]
        crlf_ok = req_b.count(b"\r\n") == req_b.count(b"\n") or before[REQ].count(b"\r\n") == 0
        doc_lf = after[DOC].count(b"\r\n") == 0
        same = before == after
        p2 = same and crlf_ok and doc_lf
        rows.append(("P2 --sync 멱등·줄끝 유지", "바이트 동일, 정본 CRLF·문서 LF 유지", "PASS" if p2 else "FAIL",
                     f"동일={same} 정본CRLF={crlf_ok} 문서LF={doc_lf}"))
        ok_all &= p2
        for i, (name, want, muts) in enumerate(CASES):
            root = setup(Path(td) / f"n{i:02d}")
            try:
                for m in muts:
                    m(root)
                C = run(root)
                failed = [c[0] for c in C if not c[2]]
                hit = any(f.startswith(want + " ") for f in failed)
                res = "PASS" if hit else "FAIL"
                detail = ", ".join(f.split(" ")[0] for f in failed) or "FAIL 없음"
            except Exception as e:  # 변조 대상이 없으면 시험 자체가 무효 → 실패로 센다
                res, detail = "FAIL", f"시험 오류: {e}"
            ok_all &= res == "PASS"
            rows.append((name, f"{want} FAIL", res, detail))
    rules = sorted({w for _, w, _ in CASES}, key=lambda x: int(x[1:]))
    out = ["# test_check_test_scenarios — 음성 시험", "",
           f"규칙별 변조 수: " + " ".join(f"{r}={sum(1 for _, w, _ in CASES if w == r)}" for r in rules), "",
           "| 시험 | 기대 | 결과 | FAIL 난 검사 |", "|---|---|---|---|"]
    out += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    n_neg = len(CASES)
    n_neg_ok = sum(1 for r in rows[2:] if r[2] == "PASS")
    out += ["", f"음성 {n_neg_ok}/{n_neg} · 양성 {sum(1 for r in rows[:2] if r[2] == 'PASS')}/2", f"종합: {'PASS' if ok_all else 'FAIL'}"]
    sys.stdout.buffer.write(("\n".join(out) + "\n").encode("utf-8"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
