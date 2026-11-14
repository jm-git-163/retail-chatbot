"""줄끝 회귀 검사 — 변경한 파일이 기준 커밋의 줄끝을 유지하는지 본다.

기준: 기본 e862894(W1-P3-04 개정 1 착수 전). 파일이 그 커밋에 없으면 HEAD~ → HEAD 순으로 찾고, 어디에도 없으면(새 파일) 혼합 금지만 본다.
판정: 기준이 CR 0 이면 지금도 CR 0, 기준이 모든 줄 CRLF 이면 지금도 모든 줄 CRLF.
사용(저장소 루트에서): python eol_check.py <기준커밋> <파일...>
"""
import subprocess
import sys


def blob(rev, path):
    r = subprocess.run(["git", "show", f"{rev}:./{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def kind(b):
    cr, lf = b.count(b"\r\n"), b.count(b"\n")
    if b.count(b"\r") == 0:
        return "LF", 0
    if cr == lf:
        return "CRLF", cr
    return "혼합", b.count(b"\r")


base = sys.argv[1]
ok = True
print("| 파일 | 기준 | 기준 줄끝(CR 수) | 지금 줄끝(CR 수) | 판정 |\n|---|---|---|---|---|")
for p in sys.argv[2:]:
    now = open(p, "rb").read()
    ref, b = None, None
    for rev in (base, "HEAD~", "HEAD"):
        b = blob(rev, p)
        if b is not None:
            ref = rev
            break
    nk, nc = kind(now)
    if b is None:
        good = nk != "혼합"
        print(f"| {p} | (새 파일) | — | {nk}({nc}) | {'OK' if good else 'NG'} |")
    else:
        bk, bc = kind(b)
        good = nk == bk
        print(f"| {p} | {ref} | {bk}({bc}) | {nk}({nc}) | {'OK' if good else 'NG'} |")
    ok &= good
print(f"\n종합: {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
