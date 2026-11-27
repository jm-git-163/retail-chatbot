"""gen_test_report.py 시험 — 고정 데이터(app/tools/fixtures/test_report)로 양성·음성 시험을 돌린다.

양성: 정상 생성 PASS·R-11 머리말·LF, JUnit 4형태(+중첩·네임스페이스) 손계산 대조, 커버리지·결함 손계산 대조, 조건부 합격·합격 판정 경로.
음성: 보고서 숫자 1개 변경, JSON 숫자 변경, 캡처 삭제, JUnit 에 failure 추가 후 이전 보고서 verify, RUN_TS 형식 오류, 깨진 XML 등.
사용 (산출물 루트 실습산출물/1주차 에서): python app/tools/test_gen_test_report.py
종료 코드: 0 = 모든 시험 기대대로, 1 = 그 외
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gen_test_report as g  # noqa: E402

FIX = HERE / "fixtures" / "test_report"
GEN = HERE / "gen_test_report.py"
TS = "2611150930"
REPORT = f"W1-P8-02_테스트결과보고서_{TS}.md"
JSONF = f"W1-P8-02_테스트집계_{TS}.json"

# 손계산(고정 데이터 XML 주석에도 같은 값) — (총계, 통과, 실패, 오류, 건너뜀, 소요)
HAND = {
    "run/unit/api-gateway--TEST-com.example.gateway.RouteTest.xml": (3, 2, 0, 0, 1, 0.412),   # Gradle
    "run/unit/retrieval-service--pytest.xml": (4, 1, 1, 1, 1, 1.250),                          # pytest ≥ 5.1
    "run/unit/web--vitest.xml": (3, 2, 1, 0, 0, 0.900),                                        # Vitest
    "run/e2e/junit.xml": (2, 2, 0, 0, 0, 12.345),                                              # Playwright
    "run/integration/integration--pytest.xml": (2, 2, 0, 0, 0, 3.500),                         # pytest 구버전(time 없음)
}
NESTED = """<?xml version="1.0"?>
<testsuites xmlns="urn:x">
  <testsuite name="outer" time="2.0">
    <testsuite name="inner" time="1.5">
      <testcase name="a" classname="c" time="1.0"/>
      <testcase name="b" classname="c" time="0.5"><failure message="m"/><error message="e"/></testcase>
    </testsuite>
    <testcase name="c" classname="c" time="0.5"><error message="x"/></testcase>
  </testsuite>
  <testsuite name="nt">
    <testcase name="d" classname="c" time="0.25"><skipped/></testcase>
  </testsuite>
</testsuites>
"""
NESTED_HAND = (4, 1, 1, 1, 1, 2.25)   # b 는 failure 우선 → 실패. 소요 = outer 2.0 + nt(time 없음 → testcase 0.25)


def setup(root: Path) -> Path:
    shutil.copytree(FIX, root)
    return root


def gen_args(root: Path, defects: bool = True, ts: str = TS) -> list[str]:
    a = ["--unit-dir", str(root / "run/unit"), "--integration-dir", str(root / "run/integration"),
         "--e2e-dir", str(root / "run/e2e"), "--out-dir", str(root), "--run-ts", ts,
         "--scenarios", str(root / "scenarios.md"), "--req", str(root / "req.md"), "--risks", str(root / "risks.md")]
    return a + (["--defects", str(root / "defects.json")] if defects else [])


def run(args: list[str]) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(GEN), *args], capture_output=True)
    return p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")


def rw(path: Path, old: str, new: str) -> None:
    t = path.read_text(encoding="utf-8")
    assert old in t, f"변조 대상 없음: {path.name}: {old[:60]}"
    path.write_text(t.replace(old, new, 1), encoding="utf-8", newline="\n")


def counts(r: dict) -> tuple:
    c = g._counts(r["cases"])
    return (c["total"], c["passed"], c["failed"], c["error"], c["skipped"], round(r["time"], 3))


def main() -> int:
    rows: list[tuple[str, str, bool, str]] = []

    def add(kind, name, ok, detail=""):
        rows.append((kind, name, bool(ok), detail))

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # ---------------- 양성
        base = setup(td / "base")
        code, out = run(gen_args(base))
        rp, jp = base / REPORT, base / JSONF
        add("양성", "P01 정상 생성 → 종료 0·자체 대조 PASS", code == 0 and "자체 대조: PASS" in out and rp.is_file() and jp.is_file(),
            f"exit={code}")
        code2, out2 = run(["--verify-only", str(rp)])
        add("양성", "P02 --verify-only 원본 → PASS", code2 == 0, f"exit={code2}")
        text = rp.read_text(encoding="utf-8") if rp.is_file() else ""
        head = text.split("\n")[:10]
        keys = [l.split("|")[1].strip() for l in head if l.startswith("| ") and l.count("|") >= 3]
        want_keys = ["항목", "문서 ID", "주차·단계", "작성일", "입력(근거)", "상태"]
        add("양성", "P03 R-11 머리말 표로 시작(제목 다음)", head[0].startswith("# ") and keys == want_keys, f"{keys}")
        lf = all(b"\r" not in p.read_bytes() for p in (rp, jp))
        add("양성", "P04 보고서·JSON 줄끝 LF", lf)
        summ = g.section(text, "summary") or ""
        sl = summ.split("\n")
        add("양성", "P05 요약 3줄(합격 여부·핵심 수치·남은 이슈)", len(sl) == 3 and sl[0].startswith("- **합격 여부:")
            and sl[1].startswith("- **핵심 수치:**") and sl[2].startswith("- **남은 이슈:**"), f"{len(sl)}줄")
        # JUnit 형태별 손계산 — 두 구현(트리·스트리밍) 모두
        for rel, want in HAND.items():
            p = FIX / rel
            a_, b_ = counts(g.parse_junit_tree(p)), counts(g.recount_junit(p))
            add("양성", f"P06 손계산 {rel.split('/')[-1]}", a_ == want and b_ == want, f"트리={a_} 스트림={b_} 손={want}")
        nx = td / "nested.xml"
        nx.write_text(NESTED, encoding="utf-8", newline="\n")
        a_, b_ = counts(g.parse_junit_tree(nx)), counts(g.recount_junit(nx))
        add("양성", "P07 손계산 중첩 testsuite·네임스페이스·failure+error", a_ == NESTED_HAND and b_ == NESTED_HAND,
            f"트리={a_} 스트림={b_} 손={NESTED_HAND}")
        j = json.loads(jp.read_text(encoding="utf-8")) if jp.is_file() else {}
        L = j.get("layers", {})
        got_l = {k: (v["total"], v["passed"], v["failed"], v["error"], v["skipped"], v["time"]) for k, v in L.items()}
        want_l = {"단위": (10, 5, 2, 1, 2, 2.562), "통합": (2, 2, 0, 0, 0, 3.5), "E2E": (2, 2, 0, 0, 0, 12.345)}
        add("양성", "P08 층별 집계 = 손계산 합", got_l == want_l, f"{got_l}")
        cov = j.get("coverage", {})
        got_c = (cov.get("must_verified"), cov.get("must_total"), cov.get("must_full"), cov.get("ac_verified"), cov.get("ac_total"))
        add("양성", "P09 Must AC 검증 3/5·조항 완전 2/5·전체 4/7", got_c == (3, 5, 2, 4, 7), f"{got_c}")
        st = {r["id"]: r["status"] for r in j.get("scenarios", [])}
        want_st = {"TS-S1-01": "통과", "TS-S1-02": "통과", "TS-S1-03": "통과", "TS-S1-04": "통과", "TS-S1-05": "결과 없음",
                   "TS-S1-06": "실패(캡처 누락)", "TS-S1-07": "결과 없음"}
        add("양성", "P10 시나리오 판정(단위 TS-ID 없음 → 결과 없음, 캡처 누락 → 실패)", st == want_st, f"{st}")
        unv = {u["ac"]: u["reason"] for u in cov.get("unverified", [])}
        want_u = {"AC-FR02-2": "시나리오 없음", "AC-FR02-3": "실패", "AC-FR03-2": "시나리오는 있으나 실행 결과 없음"}
        add("양성", "P11 미검증 AC 사유 3종", unv == want_u, f"{unv}")
        dfs = j.get("defects", [])
        autos = [d for d in dfs if d["id"].startswith("AUTO-")]
        merged = [d for d in dfs if d["source"] == "자동+수동"]
        manual = [d for d in dfs if d["source"] == "수동"]
        add("양성", "P12 결함: 자동 3(실패 2·오류 1) + testcase 키 병합 1 + 수동 1",
            len(autos) == 3 and len(merged) == 1 and merged[0]["상태"] == "조치 중" and [d["id"] for d in manual] == ["D-001"],
            f"자동={len(autos)} 병합={len(merged)} 수동={[d['id'] for d in manual]}")
        add("양성", "P13 캡처 3/4·문서 밖 캡처 extra_debug.png·판정 불합격",
            (j.get("captures_found"), j.get("captures_expected"), j.get("extra_captures"), j.get("verdict"))
            == (3, 4, ["extra_debug.png"], "불합격"), f"{j.get('captures_found')}/{j.get('captures_expected')} {j.get('verdict')}")
        add("양성", "P14 캡처 썸네일 <img width> + 상대 경로 링크 ≥ 3", text.count('<img src="run/e2e/') == 3 and 'width="240"' in text)
        # 조건부 합격: 남은 실패·오류와 미검증 Must AC 를 모두 '수용' 결함에 연결
        cp = setup(td / "cond")
        acc = [{"testcase": d["testcase"], "상태": "수용", "원인 분류": "알려진 이슈", "조치": "2주차"} for d in autos]
        acc.append({"id": "D-001", "증상": "알려진 이슈", "원인 분류": "범위", "조치": "2주차", "상태": "수용",
                    "ac": ["AC-FR02-2", "AC-FR02-3"]})
        (cp / "defects.json").write_text(json.dumps(acc, ensure_ascii=False), encoding="utf-8", newline="\n")
        code, out = run(gen_args(cp))
        add("양성", "P15 판정 경로: 전부 '수용' → 조건부 합격", code == 0 and "판정: 조건부 합격" in out, out.splitlines()[3] if out else "")
        # 합격: 실패 제거 + 캡처 보충 + AC-FR02-2 시나리오 연결, 결함 파일 없음
        ok = setup(td / "pass")
        rw(ok / "run/unit/retrieval-service--pytest.xml", '<failure message="assert 3 == 4">', '<system-out>')
        rw(ok / "run/unit/retrieval-service--pytest.xml", "E       assert 3 == 4</failure>", "E       assert 3 == 4</system-out>")
        rw(ok / "run/unit/retrieval-service--pytest.xml", "<error message=", "<system-err message=")
        rw(ok / "run/unit/retrieval-service--pytest.xml", "</error>", "</system-err>")
        rw(ok / "run/unit/web--vitest.xml", "<failure message=", "<system-err message=")
        rw(ok / "run/unit/web--vitest.xml", "</failure>", "</system-err>")
        shutil.copy(ok / "run/e2e/TS-S1-06_01_질문전송.png", ok / "run/e2e/TS-S1-06_02_없음안내.png")
        rw(ok / "scenarios.md", "| 관련 AC | AC-FR02-1 |", "| 관련 AC | AC-FR02-1, AC-FR02-2 |")
        code, out = run(gen_args(ok, defects=False))
        add("양성", "P16 판정 경로: 실패 0·Must 100%·결함 0 → 합격", code == 0 and "판정: 합격" in out, out.splitlines()[3] if out else "")
        # 실제 정본·시나리오 문서 + 결과 폴더 없음(클러스터 미기동 상황) → 미실행·불합격이지만 자체 대조 PASS
        real = td / "real"
        real.mkdir()
        code, out = run(["--out-dir", str(real), "--run-ts", TS, "--unit-dir", str(real / "없음")])
        add("양성", "P17 실제 정본·시나리오 + 결과 없음 → 미실행 층 3·불합격·자체 대조 PASS",
            code == 0 and "미실행 층 단위, 통합, E2E" in out and "판정: 불합격" in out, f"exit={code}")

        # ---------------- 음성: 기준 보고서를 복사해 변조 후 verify → 종료 1
        def neg(name, mutate, want_code=1, verify=True, must_in=None):
            root = td / f"n{len(rows):02d}"
            shutil.copytree(base, root)
            try:
                res = mutate(root)
                if verify:
                    code, out = run(["--verify-only", str(root / REPORT)])
                else:
                    code, out = res
                hit = code == want_code and (must_in is None or must_in in out)
                add("음성", name, hit, f"exit={code} " + " / ".join(l.strip() for l in out.splitlines()[1:3])[:160])
            except Exception as e:  # 변조 대상이 없으면 시험 무효 → 실패로 센다
                add("음성", name, False, f"시험 오류: {e}")

        neg("N01 보고서 층별 표 숫자 1개 변경(단위 통과 5→6)",
            lambda r: rw(r / REPORT, "| 단위 | 3 | 10 | 5 |", "| 단위 | 3 | 10 | 6 |"), must_in="구간 layers")
        neg("N02 요약 Must AC 숫자 변경(3/5→4/5)",
            lambda r: rw(r / REPORT, "Must AC 검증 3/5", "Must AC 검증 4/5"), must_in="구간 summary")
        neg("N03 서비스 소계 소요 변경", lambda r: rw(r / REPORT, "| 1.250 |", "| 1.251 |"), must_in="구간 services")
        neg("N04 시나리오 판정 변경(실패(캡처 누락)→통과)",
            lambda r: rw(r / REPORT, "| 1/2 | 실패(캡처 누락) |", "| 1/2 | 통과 |"), must_in="구간 scenarios")
        neg("N05 결함 상태 변경(열림→해결)", lambda r: rw(r / REPORT, "| 캡처 호출 추가 | 열림 |", "| 캡처 호출 추가 | 해결 |"),
            must_in="구간 defects")
        neg("N06 JSON 숫자 변경(단위 passed 5→6)",
            lambda r: (lambda p: p.write_text(p.read_text(encoding="utf-8").replace('"passed": 5,', '"passed": 6,', 1),
                                              encoding="utf-8", newline="\n"))(r / JSONF), must_in="JSON 'layers'")
        neg("N07 캡처 파일 삭제", lambda r: (r / "run/e2e/TS-S1-01_02_추천카드.png").unlink(), must_in="깨진 링크")
        neg("N08 JUnit 에 failure 추가 후 이전 보고서 verify",
            lambda r: rw(r / "run/integration/integration--pytest.xml",
                         '<testcase classname="test_db" name="test_db_ping" time="1.000"/>',
                         '<testcase classname="test_db" name="test_db_ping" time="1.000"><failure message="down"/></testcase>'),
            must_in="구간 layers")
        neg("N09 E2E testcase 를 skipped 로 바꾼 뒤 이전 보고서 verify",
            lambda r: rw(r / "run/e2e/junit.xml", 'TS-S1-06 조건 불일치 → 없음 안내" classname="chat.spec.ts" time="2">\n</testcase>',
                         'TS-S1-06 조건 불일치 → 없음 안내" classname="chat.spec.ts" time="2">\n<skipped/></testcase>'),
            must_in="구간")
        neg("N10 구간 표지 삭제", lambda r: rw(r / REPORT, "<!-- S:unverified -->\n", ""), must_in="구간 unverified")
        neg("N11 썸네일 링크를 없는 파일로", lambda r: rw(r / REPORT, 'src="run/e2e/TS-S1-01_01_', 'src="run/e2e/XX-S1-01_01_'),
            must_in="깨진 링크")
        neg("N12 JSON 파일 삭제", lambda r: (r / JSONF).unlink(), must_in="집계 JSON 없음")
        for bad in ("261115093", "26111509300", "2611319930", "26-11-1509", "abcdefghij"):
            def mk(b):
                def f(r):
                    for p in r.glob("W1-P8-02_*"):
                        p.unlink()
                    c, o = run(gen_args(r, ts=b))
                    if list(r.glob("W1-P8-02_*")):
                        return 0, o + " (보고서가 생성됨)"
                    return c, o
                return f
            neg(f"N13 RUN_TS 형식 오류 '{bad}' → 종료 2·파일 생성 안 함", mk(bad), want_code=2, verify=False, must_in="RUN_TS")
        neg("N14 깨진 JUnit XML → 종료 2", lambda r: (rw(r / "run/unit/web--vitest.xml", "</testsuites>", ""), run(gen_args(r)))[1],
            want_code=2, verify=False, must_in="파싱 실패")
        neg("N15 defects.json 수동 결함 id 누락 → 종료 2",
            lambda r: ((r / "defects.json").write_text('[{"증상": "x"}]', encoding="utf-8"), run(gen_args(r)))[1],
            want_code=2, verify=False, must_in="id")

    pos = [r for r in rows if r[0] == "양성"]
    negs = [r for r in rows if r[0] == "음성"]
    out = ["# test_gen_test_report — 양성·음성 시험", "", "| 구분 | 시험 | 결과 | 값 |", "|---|---|---|---|"]
    out += [f"| {k} | {n} | {'PASS' if ok else 'FAIL'} | {d.replace('|', '/')} |" for k, n, ok, d in rows]
    all_ok = all(r[2] for r in rows)
    out += ["", f"양성 {sum(r[2] for r in pos)}/{len(pos)} · 음성 {sum(r[2] for r in negs)}/{len(negs)} · 합계 {sum(r[2] for r in rows)}/{len(rows)}",
            f"종합: {'PASS' if all_ok else 'FAIL'}"]
    sys.stdout.buffer.write(("\n".join(out) + "\n").encode("utf-8"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
