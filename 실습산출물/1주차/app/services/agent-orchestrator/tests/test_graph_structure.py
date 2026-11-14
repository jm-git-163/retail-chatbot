"""그래프 구조·상태 스키마·정본 사본 동기화 — graph_spec.json·설계서 §1 Mermaid·툴 계약."""
from __future__ import annotations

import json
import re
import typing

import pytest

from app import spec
from langgraph.graph.message import add_messages

from app.state import AgentState, merge_by_id, merge_variants, sum_usage

from .conftest import GRAPH, P3

REDUCER_NAME = {add_messages: "add_messages", merge_by_id: "merge_by_id", merge_variants: "merge_variants", sum_usage: "sum_usage"}


def mermaid_edges(text: str) -> set[tuple[str, str]]:
    return set(re.findall(r"^\s*(\w+)\s*-\.?->\s*(\w+);?", text, re.M)) | set(re.findall(r"^\s*(\w+)\s*-->\s*(\w+);?", text, re.M))


def test_edges_equal_graph_spec_next():
    drawn = mermaid_edges(GRAPH.get_graph().draw_mermaid())
    gs = spec.graph_spec()
    want = {(n, x) for n, v in gs["nodes"].items() for x in v["next"]} | {("__start__", gs["entry"])}
    assert drawn == want


def test_edges_equal_design_doc_mermaid():
    doc = P3 / "W1-P3-04_에이전트그래프설계서.md"
    if not doc.exists():
        pytest.skip("설계서 없음")
    blk = re.search(r"## 1\. 그래프.*?```mermaid\n(.*?)```", doc.read_text(encoding="utf-8"), re.S)
    assert mermaid_edges(blk.group(1)) == mermaid_edges(GRAPH.get_graph().draw_mermaid())


def test_state_fields_and_reducers_equal_graph_spec():
    hints = typing.get_type_hints(AgentState, include_extras=True)
    got = {}
    for k, t in hints.items():
        meta = getattr(t, "__metadata__", None)
        if not meta:
            got[k] = "overwrite"
        else:
            f = meta[0]
            got[k] = REDUCER_NAME.get(f) or ("operator.add" if getattr(f, "__name__", "") == "add" else f.__name__)
    assert got == spec.graph_spec()["state"]


def test_no_supervisor_package_and_no_checkpointer():
    import importlib.util
    assert importlib.util.find_spec("langgraph_supervisor") is None
    assert GRAPH.checkpointer is None


def test_worker_limits_follow_n_rule():
    for w in spec.workers():
        nd = spec.node(w)
        assert nd["model_call_limit"] == nd["tool_call_limit"] + 1
        assert nd["search_recursion_limit"] == 5 * nd["tool_call_limit"] + 6


@pytest.mark.parametrize("name", ["graph_spec.json"] + [f"tools/{p}" for p in
                         ["error.schema.json", "get_categories.json", "get_products.json", "get_promotions.json",
                          "search_graph.json", "search_hybrid.json"]])
def test_service_copies_equal_design_originals(name):
    """Docker 빌드 컨텍스트(app/)는 P3_설계에 닿지 않아 서비스 안 사본을 쓴다 — 사본이 정본과 바이트 단위로 같아야 한다."""
    src = P3 / "agent" / name
    if not src.exists():
        pytest.skip("P3_설계 없음(서비스 폴더 밖 실행)")
    dst = (spec.SPEC_PATH if name == "graph_spec.json" else spec.CONTRACTS_DIR / name.split("/", 1)[1])
    assert dst.read_bytes() == src.read_bytes(), f"{dst} ≠ {src}"


def test_pinned_versions_match_design():
    from importlib.metadata import version
    assert {k: version(k) for k in ("langgraph", "langchain", "langchain-openai")} == spec.graph_spec()["versions"]
    assert version("langchain-core") == "1.8.0"


def test_tool_names_bound_per_worker_equal_contracts():
    used = {t for n in spec.graph_spec()["nodes"].values() for t in n["tools"]}
    assert used == set(spec.tool_contracts())
    assert json.loads(json.dumps(spec.error_schema()))["properties"]["error"]["properties"]["code"]["enum"] == \
           ["BAD_INPUT", "NOT_FOUND", "TIMEOUT", "UPSTREAM_ERROR"]
