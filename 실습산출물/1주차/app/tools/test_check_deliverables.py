"""check_deliverables.py 음성·양성 시험 — 산출물 루트 사본을 변조해 규칙(D1~D5)마다 FAIL 이 나는지 확인한다.

사용(산출물 루트 실습산출물/1주차 에서): python app/tools/test_check_deliverables.py
- 사본: 임시 폴더에 <repo>/실습산출물/1주차 구조로 복사한다(node_modules·.venv·build 등 무거운 폴더 제외).
  저장소 루트 파일은 목록이 가리키는 CLAUDE.md·README.md·.editorconfig·.gitignore·.env.example 만 복사한다(.env 는 복사·열람하지 않음).
- 음성 시험: 변조 1건마다 새 사본을 만들고, 기대한 규칙이 FAIL 인지 본다(다른 규칙 결과는 참고로만 출력).
- 양성 시험: 원본 사본은 D1~D4 PASS·D5 미실행, 제외 규칙(.gitkeep·하위 폴더)은 FAIL 을 만들지 않음, urls 출력에 주소가 있으면 D5 PASS.
건수는 코드로 센다(마지막 줄).
"""
from __future__ import annotations


import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_deliverables as c  # noqa: E402

SRC = c.ROOT                                   # 실습산출물/1주차
REPO = SRC.parents[1]
SKIP = {"node_modules", ".venv", "build", ".gradle", "test-results", "dist", "__pycache__", ".pytest_cache",
        "playwright-report", ".ruff_cache"}
REPO_FILES = ["CLAUDE.md", "README.md", ".editorconfig", ".gitignore", ".env.example"]
D1, D2, D3, D4, D5 = (k for k in ("D1 산출물목록 경로", "D2 요약 문서 경로", "D3 단계 폴더 파일 이름",
                                  "D4 FR 수 = 정본", "D5 접속 주소(urls.ps1)"))


def make_copy(tmp: Path) -> Path:
    repo = tmp / "repo"
    root = repo / SRC.parent.name / SRC.name
    shutil.copytree(SRC, root, ignore=lambda d, names: [n for n in names if n in SKIP])
    for f in REPO_FILES:
        if (REPO / f).exists():
            shutil.copy2(REPO / f, repo / f)
    return root


def paths(root: Path):
    wk = c.week_of(root)
    return root / f"{wk}주차_실습요약.md", root / "00_산출물목록.md", root / "P2_분석" / f"W{wk}-P2-01_요구사항정본.md"


def edit(p: Path, old: str, new: str, count: int = 1):
    t = p.read_bytes().decode("utf-8")
    assert old in t, f"변조 대상 문자열 없음: {old[:60]}"
    p.write_bytes(t.replace(old, new, count).encode("utf-8"))


def first_fr_row(text: str, fr: str) -> str:
    for line in text.splitlines():
        if line.startswith(f"| {fr} |"):
            return line
    raise AssertionError(fr)


# ── 변조 함수: (이름, 기대 FAIL 규칙, 함수(root)) ──────────────────────
def m_index_file_deleted(r):        # 목록이 가리키는 파일 삭제
    (r / "P3_설계/W1-P3-04_에이전트그래프설계서.md").unlink()


def m_index_bogus_row(r):           # 없는 경로를 가진 행 추가
    _, idx, _ = paths(r)
    t = idx.read_bytes().decode("utf-8")
    idx.write_bytes((t + "| W1-P9-99 | 가짜 | `P8_검증/없는파일.md` | Markdown | - | 초안 |\n").encode("utf-8"))


def m_index_runts_glob_empty(r):    # <RUN_TS> 패턴에 맞는 파일이 하나도 없음
    for f in (r / "P1_기획/evidence").glob("W1-P1-01_url_check_*.txt"):
        f.unlink()
    for f in (r / "P1_기획/evidence").glob("W1-P1-01_structure_check_*.txt"):
        f.unlink()


def m_index_brace_item_missing(r):  # {a,b} 펼침 중 하나만 없음
    (r / "P3_설계/api/agent.yaml").unlink()


def m_index_range_item_missing(r):  # {1..4} 범위 중 하나만 없음
    (r / "P3_설계/screens/SCR-03.png").unlink()


def m_index_link_broken(r):         # 검증 칸 링크 대상 변조
    _, idx, _ = paths(r)
    edit(idx, "(P1_기획/W1-P1-02_검증.md)", "(P1_기획/W1-P1-02_검증_없음.md)")


def m_index_repo_root_missing(r):   # ../../ 저장소 루트 파일 없음
    (r.parents[1] / "CLAUDE.md").unlink()


def m_index_missing(r):             # 목록 파일 자체가 없음
    paths(r)[1].unlink()


def m_summary_link_broken(r):
    s, _, _ = paths(r)
    edit(s, "(P4_개발/W1-P4-03_검증.md)", "(P4_개발/W1-P4-33_검증.md)")


def m_summary_tick_broken(r):
    s, _, _ = paths(r)
    t = s.read_bytes().decode("utf-8")
    s.write_bytes((t + "\n참고: `app/scripts/없는스크립트.ps1`\n").encode("utf-8"))


def m_summary_missing(r):
    paths(r)[0].unlink()


def m_name_no_prefix(r):            # 규칙 밖 이름
    (r / "P4_개발/notes.md").write_bytes(b"x\n")


def m_name_stage_mismatch(r):       # 폴더 번호와 ID 단계 불일치
    (r / "P4_개발/W1-P5-01_x.md").write_bytes(b"x\n")


def m_name_week_mismatch(r):        # 주차 불일치
    (r / "P2_분석/W2-P2-01_x.md").write_bytes(b"x\n")


def m_name_no_underscore(r):        # 구분자 _ 없음
    (r / "P8_검증/W1-P8-03검증.md").write_bytes(b"x\n")


def m_name_one_digit(r):            # 순번 한 자리
    (r / "P1_기획/W1-P1-1_x.md").write_bytes(b"x\n")


def m_stage_folder_missing(r):      # 단계 폴더 하나 없음
    shutil.rmtree(r / "P7_배포")


def m_stage_folder_dup(r):          # 같은 번호 폴더 두 개
    (r / "P7_배포2").mkdir()


def m_fr_row_removed(r):            # 요약 FR 표 행 하나 삭제
    s, _, _ = paths(r)
    t = s.read_bytes().decode("utf-8")
    edit(s, first_fr_row(t, "FR-20") + "\n", "")


def m_fr_row_duplicated(r):         # 개수는 같지만 FR-19 중복·FR-20 누락
    s, _, _ = paths(r)
    t = s.read_bytes().decode("utf-8")
    edit(s, first_fr_row(t, "FR-20"), first_fr_row(t, "FR-19"))


def m_fr_req_added(r):              # 정본에 FR-21 추가
    _, _, q = paths(r)
    t = q.read_bytes().decode("utf-8")
    row = first_fr_row(t.replace("\r\n", "\n"), "FR-20")
    nl = "\r\n" if "\r\n" in t else "\n"
    edit(q, row + nl, row + nl + row.replace("FR-20", "FR-21") + nl)


def m_fr_table_outside_section(r):  # FR 표를 §1 밖으로 옮김(§1 에서 0건)
    s, _, _ = paths(r)
    edit(s, "## 1. 요구 대비 구현 범위", "## 1-x. 요구 대비 구현 범위")


URLS_BAD = "웹  http://localhost:9090  Ingress  200\n"
URLS_GOOD = "구분 주소 접근 확인\n웹  http://localhost:8080  Ingress  200\n"

NEGATIVE = [
    ("목록 파일 삭제됨", D1, m_index_file_deleted),
    ("목록에 없는 경로 행", D1, m_index_bogus_row),
    ("<RUN_TS> 글롭 일치 0", D1, m_index_runts_glob_empty),
    ("{a,b} 항목 하나 없음", D1, m_index_brace_item_missing),
    ("{1..4} 항목 하나 없음", D1, m_index_range_item_missing),
    ("목록 링크 대상 없음", D1, m_index_link_broken),
    ("../../ 저장소 루트 파일 없음", D1, m_index_repo_root_missing),
    ("목록 파일 없음", D1, m_index_missing),
    ("요약 링크 대상 없음", D2, m_summary_link_broken),
    ("요약 백틱 경로 없음", D2, m_summary_tick_broken),
    ("요약 파일 없음", D2, m_summary_missing),
    ("접두 없는 파일 이름", D3, m_name_no_prefix),
    ("단계 번호 불일치", D3, m_name_stage_mismatch),
    ("주차 불일치", D3, m_name_week_mismatch),
    ("_ 구분자 없음", D3, m_name_no_underscore),
    ("순번 한 자리", D3, m_name_one_digit),
    ("단계 폴더 없음", D3, m_stage_folder_missing),
    ("단계 번호 폴더 중복", D3, m_stage_folder_dup),
    ("요약 FR 행 삭제", D4, m_fr_row_removed),
    ("요약 FR 중복(개수 동일)", D4, m_fr_row_duplicated),
    ("정본 FR 추가", D4, m_fr_req_added),
    ("FR 표가 §1 밖", D4, m_fr_table_outside_section),
    ("urls 출력에 8080 없음", D5, "urls_bad"),
    ("urls 출력 파일 없음", D5, "urls_missing"),
]


def run_case(mut, tmp: Path):
    root = make_copy(tmp)
    urls = None
    if mut == "urls_bad":
        urls = tmp / "urls.txt"
        urls.write_bytes(URLS_BAD.encode("utf-8"))
    elif mut == "urls_missing":
        urls = tmp / "없음.txt"
    elif mut == "urls_good_utf16":
        urls = tmp / "urls16.txt"
        urls.write_bytes(URLS_GOOD.encode("utf-16"))
    elif callable(mut):
        mut(root)
    s, i, q = paths(root)
    return c.run(root, s, i, q, urls)


def pos_exclusions(root: Path):     # 제외 규칙: .gitkeep·하위 폴더 파일은 이름 규칙 대상 아님
    (root / "P6_빌드/.gitkeep").write_bytes(b"")
    (root / "P6_빌드/evidence").mkdir(exist_ok=True)
    (root / "P6_빌드/evidence/build_아무이름.log").write_bytes(b"x\n")


def main() -> int:
    passed = failed = 0
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        # 양성 1: 원본 사본
        res = run_case(None, base / "pos0")
        ok = all(res[k]["status"] == "PASS" for k in (D1, D2, D3, D4)) and res[D5]["status"] == "미실행"
        print(f"[{'OK' if ok else 'NG'}] 양성: 원본 사본 D1~D4 PASS·D5 미실행 — "
              + ", ".join(f"{k.split()[0]}={v['status']}" for k, v in res.items()))
        passed += ok; failed += not ok
        # 양성 2: 제외 규칙
        res = run_case(pos_exclusions, base / "pos1")
        ok = res[D3]["status"] == "PASS"
        print(f"[{'OK' if ok else 'NG'}] 양성: .gitkeep·하위 폴더 파일은 D3 대상 아님 — D3={res[D3]['status']}")
        passed += ok; failed += not ok
        # 양성 3: urls 출력(UTF-16 저장본)에 주소 있음
        res = run_case("urls_good_utf16", base / "pos2")
        ok = res[D5]["status"] == "PASS"
        print(f"[{'OK' if ok else 'NG'}] 양성: urls 출력(UTF-16)에 http://localhost:8080 — D5={res[D5]['status']}")
        passed += ok; failed += not ok
        # 음성
        neg_ok = 0
        for n, (name, rule, mut) in enumerate(NEGATIVE, 1):
            try:
                res = run_case(mut, base / f"neg{n}")
                ok = res[rule]["status"] == "FAIL"
                why = {k: v for k, v in res[rule].items() if k != "status"}
                print(f"[{'OK' if ok else 'NG'}] 음성 {n:02d} {name}: {rule}={res[rule]['status']} {str(why)[:150]}")
            except Exception as e:  # 시험 자체 오류는 탐지 실패로 센다
                ok = False
                print(f"[NG] 음성 {n:02d} {name}: 시험 오류 {type(e).__name__}: {e}")
            neg_ok += ok
            passed += ok; failed += not ok
    rules = sorted({r.split()[0] for _, r, _ in NEGATIVE})
    print(f"음성 {neg_ok}/{len(NEGATIVE)} FAIL 탐지(규칙 {','.join(rules)}) · 양성 {passed - neg_ok}/3 · 전체 {passed}/{passed + failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
