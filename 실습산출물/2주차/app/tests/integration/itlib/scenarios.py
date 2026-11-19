"""시나리오 정본(P5_테스트/W1-P5-01_테스트시나리오.md) 파싱 — app/tools/check_test_scenarios.py 의 parse_doc 재사용.

테스트 이름 규칙: test_ts_<그룹>_<번호>_st<단계>[_st<단계>…]_<설명>
  - gen_test_report.py 의 TS_IN_NAME_RX 가 `ts_cm_11` 같은 부분을 TS-CM-11 로 읽는다(대소문자·`-`/`_` 무시).
  - `stNN` 은 시나리오 단계 번호. 이 모듈의 coverage() 가 통합 시나리오의 모든 단계가 테스트 이름에 있는지 대조한다.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from functools import lru_cache

from .paths import SCENARIO_DOC, TOOLS_DIR

# 단계 표기 stNN(시나리오 단계 번호). TS-ID 규칙은 gen_test_report.TS_IN_NAME_RX 를 그대로 import 해 쓴다
_STEP_RX = re.compile(r"(?i)(?<![A-Za-z0-9])st(\d{2})(?!\d)")


def _load_tool(name: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@lru_cache(maxsize=None)
def integration_scenarios() -> dict[str, dict]:
    """{TS-ID: {"title", "stage", "steps": ["01", ...]}} — 층 = 통합 행만."""
    cts = _load_tool("check_test_scenarios")
    doc = cts.parse_doc(SCENARIO_DOC.read_text(encoding="utf-8"))
    out = {}
    for s in doc["scenarios"]:
        if s["fields"].get("층") == "통합":
            out[s["id"]] = {"title": s["title"], "stage": s["fields"].get("실행 단계", ""),
                            "steps": [st.get("단계", "") for st in s["steps"]]}
    return out


def ts_ids_in(name: str) -> list[str]:
    """gen_test_report.ts_ids 와 같은 규칙으로 이름에서 TS-ID 를 찾는다."""
    gtr = _load_tool("gen_test_report")
    return sorted({f"TS-{m.group(1).upper()}-{m.group(2)}" for m in gtr.TS_IN_NAME_RX.finditer(name)})


def steps_in(name: str) -> set[str]:
    return {m.group(1) for m in _STEP_RX.finditer(name)}


def coverage(test_names: list[str]) -> dict:
    """테스트 이름 목록 → 시나리오·단계 대조 결과."""
    scen = integration_scenarios()
    by_id: dict[str, list[str]] = {}
    unknown: dict[str, list[str]] = {}
    for n in test_names:
        for t in ts_ids_in(n):
            (by_id if t in scen else unknown).setdefault(t, []).append(n)
    missing_ids = sorted(set(scen) - set(by_id))
    missing_steps = {}
    for sid, info in scen.items():
        got = set().union(*(steps_in(n) for n in by_id.get(sid, []))) if by_id.get(sid) else set()
        lack = [s for s in info["steps"] if s not in got]
        if lack:
            missing_steps[sid] = lack
    multi = {n: ts_ids_in(n) for n in test_names if len(ts_ids_in(n)) > 1}
    return {"scenarios": scen, "by_id": by_id, "unknown": unknown, "missing_ids": missing_ids,
            "missing_steps": missing_steps, "multi_id_names": multi}
