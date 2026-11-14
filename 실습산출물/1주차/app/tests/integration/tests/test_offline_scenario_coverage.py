"""오프라인 검사(클러스터·환경 변수 불필요) — 시나리오 정본의 통합 층 시나리오가 모두 테스트 이름에 있는지 대조.

실행: uv run pytest -m offline
판정: ① 통합 시나리오 ID(정본 §3 층 = 통합) 전부가 testcase 이름에 있음 ② 각 시나리오의 단계 번호 전부가 stNN 으로 있음
      ③ 테스트 이름의 TS-ID 가 모두 통합 시나리오(E2E·단위 ID 나 없는 ID 0) ④ 한 이름에 TS-ID 1개
이 테스트 이름에는 TS-ID 를 넣지 않는다(보고서 매핑에 끼지 않게).
"""
from __future__ import annotations

import pytest

from itlib import scenarios

pytestmark = pytest.mark.offline

EXPECTED_INTEGRATION_COUNT = 25  # 정본 §0 요약 표 "통합 | … | 25"


def _all_test_names(request) -> list[str]:
    from conftest import ALL_ITEMS_KEY  # noqa: PLC0415 — conftest 가 -m 선택 전 목록을 stash 에 둔다

    items = request.config.stash.get(ALL_ITEMS_KEY, None) or request.session.items
    return [getattr(i, "originalname", None) or i.name for i in items]


def test_offline_integration_scenarios_parsed_from_doc():
    scen = scenarios.integration_scenarios()
    assert len(scen) == EXPECTED_INTEGRATION_COUNT, sorted(scen)
    for sid, info in scen.items():
        assert info["steps"], f"{sid} 단계 표 없음"
        assert info["stage"] in ("W1-P5-02", "W1-P7-01"), (sid, info["stage"])


def test_offline_every_integration_scenario_and_step_has_a_test(request, record_property):
    names = _all_test_names(request)
    cov = scenarios.coverage(names)
    record_property("covered_ids", len(cov["by_id"]))
    record_property("tests_with_ts_id", sum(len(v) for v in cov["by_id"].values()))
    assert not cov["missing_ids"], f"테스트가 없는 통합 시나리오: {cov['missing_ids']}"
    assert not cov["missing_steps"], f"테스트 이름에 없는 단계(stNN): {cov['missing_steps']}"
    assert not cov["unknown"], f"통합 시나리오가 아닌 TS-ID 를 쓴 테스트: {cov['unknown']}"
    assert not cov["multi_id_names"], f"TS-ID 가 2개 이상인 테스트 이름: {cov['multi_id_names']}"
    assert len(cov["by_id"]) == EXPECTED_INTEGRATION_COUNT
