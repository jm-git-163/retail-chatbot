"""check_agent_graph.py 음성 시험 — 정본·설계서 사본을 변조해 검사기가 FAIL 하는지 확인한다.

사용: uv run --with langgraph==1.2.19 --with jsonschema==4.26.0 app/tools/test_check_agent_graph.py
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_agent_graph as cg  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SPEC = "P3_설계/agent/graph_spec.json"
DOC = "P3_설계/W1-P3-04_에이전트그래프설계서.md"


def jedit(rel, fn):
    def f(root: Path):
        p = root / rel
        d = json.loads(p.read_text(encoding="utf-8"))
        fn(d)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return f


def sub(rel, old, new):
    def f(root: Path):
        p = root / rel
        t = p.read_text(encoding="utf-8")
        assert old in t, (rel, old[:40])
        p.write_text(t.replace(old, new, 1), encoding="utf-8")
    return f


CASES = [
    ("A1 툴 입력 스키마 type 오타(strin)", [jedit("P3_설계/agent/tools/search_hybrid.json", lambda d: d["input_schema"]["properties"]["query"].update(type="strin"))], "T1"),
    ("A2 툴 예시 출력이 스키마 위반(price 문자열)", [jedit("P3_설계/agent/tools/get_products.json", lambda d: d["examples"]["output"]["items"][0].update(price="36000원"))], "T1"),
    ("A3 오류 예시 code 가 enum 밖", [jedit("P3_설계/agent/tools/get_promotions.json", lambda d: d["examples"]["error"]["error"].update(code="OOPS"))], "T1"),
    ("A4 워커가 계약 없는 툴 사용", [jedit(SPEC, lambda d: d["nodes"]["faq_agent"]["tools"].append("web_search"))], "T1"),
    ("A5 critic 재생성 상한 2→3(명세 경로와 어긋남)", [jedit(SPEC, lambda d: d["limits"].update(s1_s3_regen_total=3))], "S1"),
    ("A6 S4 안별 상한 1→0", [jedit(SPEC, lambda d: d["limits"].update(s4_regen_per_variant=0))], "S1"),
    ("A7 명세 시나리오 경로에서 critic 누락", [jedit(SPEC, lambda d: d["scenarios"][0].update(path=["router", "product_agent", "responder", "__end__"]))], "S1"),
    ("A8 router 다음 노드에서 clarify 제거(간선 불일치)", [jedit(SPEC, lambda d: d["nodes"]["router"]["next"].remove("clarify"))], "G1"),
    ("A9 설계서 경로 표 변조", [sub(DOC, "| S3 | 정책 FAQ — 근거 충분 | `router → faq_agent → critic → responder → __end__` |", "| S3 | 정책 FAQ — 근거 충분 | `router → faq_agent → responder → __end__` |")], "D1"),
]


def run(muts) -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        shutil.copytree(ROOT / "P3_설계/agent", root / "P3_설계/agent")
        shutil.copy(ROOT / DOC, root / DOC)
        for m in muts:
            m(root)
        buf = io.StringIO()
        with redirect_stdout(buf):
            try:
                cg.main(["--root", str(root)])
            except Exception as e:  # noqa: BLE001  — 검사기가 죽어도 FAIL로 본다
                print(f"| X0 예외 | FAIL | {e} |")
        return [l.split("|")[1].strip().split(" ")[0] for l in buf.getvalue().splitlines() if "| FAIL |" in l]


def main() -> int:
    ok = True
    print("| 사례 | 기대 FAIL | FAIL한 검사 | 판정 |\n|---|---|---|---|")
    base = run([])
    print(f"| 원본 | (없음) | {','.join(base) or '-'} | {'OK' if not base else 'NG'} |")
    ok &= not base
    hit = 0
    for name, muts, want in CASES:
        fails = run(muts)
        good = want in fails
        hit += good
        ok &= good
        print(f"| {name} | {want} | {','.join(fails) or '-'} | {'탐지' if good else '미탐지'} |")
    # 이벤트 순서 규칙 자체의 음성 시험
    bad_seqs = {
        "citation 뒤 token": [{"type": "token", "seq": 0}, {"type": "citation"}, {"type": "token", "seq": 1}, {"type": "done"}],
        "done 2회": [{"type": "token", "seq": 0}, {"type": "done"}, {"type": "done"}],
        "done 마지막 아님": [{"type": "done"}, {"type": "agent"}],
        "seq 역순": [{"type": "token", "seq": 1}, {"type": "token", "seq": 0}, {"type": "done"}],
    }
    for name, evs in bad_seqs.items():
        good = bool(cg.event_rules(evs))
        hit += good
        ok &= good
        print(f"| E 규칙: {name} | E1 | {'위반 검출' if good else '-'} | {'탐지' if good else '미탐지'} |")
    total = len(CASES) + len(bad_seqs)
    print(f"\n탐지 {hit}/{total} · 종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
