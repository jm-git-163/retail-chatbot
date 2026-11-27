"""W2-P1-01 검증 증적 생성기 — 복사 대조 · 질문 세트 검사 · 비밀 노출 검사. 출력은 UTF-8(BOM 없음)·LF.

| 명령 | 하는 일 | 실패 조건(종료 코드 1) |
|---|---|---|
| copycheck | 1주차 app ↔ 2주차 app sha256·경로 대조(빌드 산출물·도구 캐시 제외) | 복사분 경로 집합 불일치 또는 '수정 허용 목록' 밖의 내용 차이 |
| setcheck | quick_set.jsonl 구조·시나리오 균형·기대 근거 시드 대조 | 20문항·시나리오별 5가 아님, 필수 필드 누락, ID 중복, 에이전트 불일치, 시드에 없는 기대 근거 |
| gitcheck | 커밋 대상 확인: `git add -n` 으로 단계 폴더 8개가 모두 들어가는지, 지정한 증적 파일이 .gitignore 에 걸리지 않는지 | 빠진 단계 폴더 또는 무시되는 증적 1건 이상 |
| ollamactx | Ollama server.log 의 llama.cpp 슬롯 기록(`n_tokens = N, truncated = T`)·`n_ctx` 를 집계해 입력 잘림 여부를 본다 | truncated > 0 인 슬롯 1건 이상 |
| secretscan | K8s Secret retail-secrets 의 값과 '정확히 같은' 문자열을 파일에서 찾는다. 값은 메모리에만 두고 키 이름·건수만 출력 | 1건 이상 발견 |

사용(산출물 루트 실습산출물/2주차 에서):
  python app/eval/evidence_tools.py copycheck --src ../1주차/app --dst app --out P1_기획/evidence/W2-P1-01_copycheck_<RUN_TS>.txt
  python app/eval/evidence_tools.py setcheck --out P1_기획/evidence/W2-P1-01_setcheck_<RUN_TS>.txt
  python app/eval/evidence_tools.py secretscan --paths P1_기획 P6_빌드 app/eval app/scripts --out P1_기획/evidence/W2-P1-01_secretscan_<RUN_TS>.txt
"""
from __future__ import annotations

import argparse
import base64
import collections
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quick_eval as qe  # noqa: E402

EXCLUDE_DIRS = {"build", "node_modules", ".venv", "dist", "__pycache__", ".pytest_cache", ".gradle", "test-results", "playwright-report"}
NEW_IN_W2 = {"eval/quick_eval.py", "eval/quick_set.jsonl", "eval/test_quick_eval.py", "eval/judge_calibration.py",
             "eval/evidence_tools.py", "eval/test_evidence_tools.py", "scripts/quick-eval.ps1"}
MODIFIED_IN_W2 = {"platform/k8s/base/neo4j.yaml", "scripts/apply-schemas.ps1"}     # 검증 기록 §3.1 의 기동 결함 수정
SECRET_KEYS = ("POSTGRES_PASSWORD", "NEO4J_PASSWORD", "LITELLM_MASTER_KEY")
REQUIRED = ("id", "scenario", "user_type", "message", "expected_answer", "expected_refs", "expected_agent", "expected_intent", "answerable")


def write(out: str | None, lines: list[str]) -> None:
    text = "\n".join(lines) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.write(text)


def scan_tree(root: Path) -> dict[str, str]:
    out = {}
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in EXCLUDE_DIRS]
        for f in fs:
            p = Path(d) / f
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def copycheck(src: Path, dst: Path, new=NEW_IN_W2, modified=MODIFIED_IN_W2) -> tuple[bool, list[str]]:
    a, b = scan_tree(src), scan_tree(dst)
    b_copy = {k: v for k, v in b.items() if k not in new}
    diff = sorted(k for k in a if k in b and a[k] != b[k])
    extra, missing = sorted(set(b_copy) - set(a)), sorted(set(a) - set(b_copy))
    unexpected = [k for k in diff if k not in modified]
    ok = not extra and not missing and not unexpected
    return ok, [
        f"# W2-P1-01 app 복사 대조 ({datetime.now():%Y-%m-%d %H:%M})",
        f"# 제외 폴더: {', '.join(sorted(EXCLUDE_DIRS))}",
        f"원본 {src.as_posix()} 파일 수: {len(a)}",
        f"대상 {dst.as_posix()} 파일 수(전체): {len(b)} / 복사분(2주차 신규 제외): {len(b_copy)}",
        f"경로 집합 동일(복사분): {not extra and not missing}  (대상에만: {extra} · 원본에만: {missing})",
        f"내용 다른 파일: {diff}",
        f"  허용 목록 밖의 차이: {unexpected}",
        f"2주차 신규: {sorted(new & set(b))} ({len(new & set(b))}개)",
        f"판정: {'PASS' if ok else 'FAIL'}",
    ]


def setcheck(set_path: Path, seeds: set[str] | None = None) -> tuple[bool, list[str]]:
    rows = [json.loads(l) for l in set_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    seeds = qe.seed_ids() if seeds is None else seeds
    per = collections.Counter(r.get("scenario") for r in rows)
    missing = [(r.get("id"), k) for r in rows for k in REQUIRED if k not in r or r[k] in ("", None)]
    dup = len(rows) - len({r.get("id") for r in rows})
    agent_bad = [r.get("id") for r in rows if r.get("expected_agent") != qe.AGENT_FOR.get(r.get("scenario"))]
    ref_bad = [(r.get("id"), x) for r in rows for x in r.get("expected_refs", []) if x not in seeds]
    noref = [r["id"] for r in rows if not r.get("expected_refs")]
    unans = [r["id"] for r in rows if r.get("answerable") is False]
    s4 = all(r.get("user_type") == "marketer" and r.get("channel") for r in rows if r.get("scenario") == "S4")
    ok = (len(rows) == 20 and sorted(per) == ["S1", "S2", "S3", "S4"] and all(v == 5 for v in per.values())
          and not missing and not dup and not agent_bad and not ref_bad and noref == unans and s4)
    return ok, [
        f"# W2-P1-01 질문 세트 구조 검사 ({set_path.as_posix()})",
        f"문항 수: {len(rows)}", f"시나리오별: {dict(sorted(per.items()))}", f"ID 중복: {dup}",
        f"필수 필드 누락: {missing}", f"기대 에이전트 불일치: {agent_bad}", f"기대 근거가 시드에 없는 ID: {ref_bad}",
        f"기대 근거 없음 문항 = answerable=False 문항: {noref} = {unans} → {noref == unans}",
        f"S4 marketer+channel: {s4}", f"판정: {'PASS' if ok else 'FAIL'}",
    ]


STAGES = ("P1_기획", "P2_분석", "P3_설계", "P4_개발", "P5_테스트", "P6_빌드", "P7_배포", "P8_검증")


def gitcheck(root: Path, must_track: list[str]) -> tuple[bool, list[str]]:
    """root(산출물 루트) 아래를 git add --dry-run 으로 보고, 단계 폴더별 커밋 대상 수와 증적 파일의 무시 여부를 센다."""
    git = ["git", "-c", "core.quotepath=off"]
    added = subprocess.run(git + ["add", "-n", "."], cwd=root, capture_output=True, encoding="utf-8").stdout.splitlines()
    tracked = subprocess.run(git + ["ls-files", "."], cwd=root, capture_output=True, encoding="utf-8").stdout.splitlines()
    paths = [l.split("'", 2)[1] if l.startswith("add '") else l for l in added] + tracked
    prefix = subprocess.run(git + ["rev-parse", "--show-prefix"], cwd=root, capture_output=True, encoding="utf-8").stdout.strip()
    rel = [x[len(prefix):] if prefix and x.startswith(prefix) else x for x in paths]
    per = {st: sum(1 for x in rel if x.startswith(st + "/")) for st in STAGES}
    ignored = [m for m in must_track if subprocess.run(git + ["check-ignore", "-q", m], cwd=root).returncode == 0]
    ok = all(per.values()) and not ignored
    return ok, [
        f"# W2-P1-01 커밋 대상 확인(git add --dry-run + ls-files) ({datetime.now():%Y-%m-%d %H:%M})",
        f"커밋 대상(추가 예정 + 추적 중) 파일 수: {len(set(rel))}  · app/: {sum(1 for x in set(rel) if x.startswith('app/'))}",
        f"단계 폴더별: {per}", f"빠진 단계 폴더: {[k for k, v in per.items() if not v]}",
        f"증적 무시 여부 검사 {len(must_track)}건 → .gitignore 에 걸림: {ignored}", f"판정: {'PASS' if ok else 'FAIL'}",
    ]


def ollamactx(log: Path) -> tuple[bool, list[str]]:
    import re
    text = log.read_text(encoding="utf-8", errors="replace")
    slots = [(int(a), int(b)) for a, b in re.findall(r"n_tokens = (\d+), truncated = (\d+)", text)]
    times = re.findall(r"time=(\S+)", text)
    ctx = sorted(set(re.findall(r"n_ctx_slot = (\d+)", text)) | set(re.findall(r"n_ctx\s+= (\d+)", text)))
    trunc = sum(1 for _, t in slots if t > 0)
    ok = trunc == 0
    return ok, [
        f"# W2-P1-01 Ollama 컨텍스트 잘림 확인 ({log.name})",
        f"로그 시각 범위: {times[0] if times else '-'} ~ {times[-1] if times else '-'}",
        f"슬롯 기록 수: {len(slots)} · truncated > 0: {trunc}",
        f"슬롯 n_tokens 최대: {max((n for n, _ in slots), default=None)} · n_ctx 값: {ctx}",
        "한계: 슬롯 줄에는 시각·요청 ID 가 없어 요청별 대응은 불가(로그 범위 안의 모든 호출 합산)",
        f"판정: {'PASS' if ok else 'FAIL'}",
    ]


def k8s_secret_values(namespace: str = "app") -> dict[str, str]:
    """kubectl 로 retail-secrets 값을 읽어 메모리에만 둔다(출력·저장 금지)."""
    raw = subprocess.run(["kubectl", "-n", namespace, "get", "secret", "retail-secrets", "-o", "json"],
                         capture_output=True, check=True).stdout
    data = json.loads(raw.decode("utf-8"))["data"]
    return {k: base64.b64decode(data[k]).decode("utf-8") for k in SECRET_KEYS if data.get(k)}


def secretscan(paths: list[Path], values: dict[str, str]) -> tuple[bool, list[str]]:
    needles = {k: v.encode("utf-8") for k, v in values.items() if len(v) >= 8}   # 너무 짧은 값은 오탐 방지로 제외(현재 키는 모두 32자 이상)
    hits = {k: 0 for k in needles}
    files = 0
    for root in paths:
        for p in ([root] if root.is_file() else [x for x in root.rglob("*") if x.is_file()]):
            if any(part in EXCLUDE_DIRS for part in p.parts):
                continue
            files += 1
            b = p.read_bytes()
            for k, n in needles.items():
                hits[k] += b.count(n)
    total = sum(hits.values())
    return total == 0, [
        f"# W2-P1-01 비밀 노출 검사 ({datetime.now():%Y-%m-%d %H:%M}) — 값은 출력하지 않음",
        f"대상 경로: {[p.as_posix() for p in paths]}", f"검사 파일 수: {files}",
        f"검사 키(값 길이 8 이상): {sorted(needles)}", f"키별 일치 건수: {hits}", f"판정: {'PASS' if total == 0 else 'FAIL'}",
    ]


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("copycheck"); c.add_argument("--src", required=True); c.add_argument("--dst", required=True); c.add_argument("--out")
    s = sub.add_parser("setcheck"); s.add_argument("--set", default=str(here / "quick_set.jsonl")); s.add_argument("--out")
    g = sub.add_parser("gitcheck"); g.add_argument("--root", default="."); g.add_argument("--must-track", nargs="*", default=[]); g.add_argument("--out")
    o = sub.add_parser("ollamactx"); o.add_argument("--log", required=True); o.add_argument("--out")
    x = sub.add_parser("secretscan"); x.add_argument("--paths", nargs="+", required=True); x.add_argument("--namespace", default="app"); x.add_argument("--out")
    a = p.parse_args(argv)
    if a.cmd == "copycheck":
        ok, lines = copycheck(Path(a.src), Path(a.dst))
    elif a.cmd == "ollamactx":
        ok, lines = ollamactx(Path(a.log))
    elif a.cmd == "gitcheck":
        ok, lines = gitcheck(Path(a.root), a.must_track)
    elif a.cmd == "setcheck":
        ok, lines = setcheck(Path(a.set))
    else:
        ok, lines = secretscan([Path(x) for x in a.paths], k8s_secret_values(a.namespace))
    write(a.out, lines)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
