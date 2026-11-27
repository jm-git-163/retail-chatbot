"""RRF — 손 계산 기대값과 비교. score = Σ 1/(k + rank), rank 는 1부터."""
import pytest

from retrieval_service.rrf import rrf_fuse

EXACT = dict(rel=1e-12, abs=0)


def as_map(fused):
    return {f.key: (f.score, f.ranks) for f in fused}


def test_hand_computed_k60_order_scores_and_ranks():
    fused = rrf_fuse({"bm25": ["a", "b", "c"], "vector": ["b", "d", "a"]}, k=60)
    # a: 1/61 + 1/63, b: 1/62 + 1/61, c: 1/63(BM25만), d: 1/62(벡터만)
    assert [f.key for f in fused] == ["b", "a", "d", "c"]
    m = as_map(fused)
    assert m["b"][0] == pytest.approx(1 / 61 + 1 / 62, **EXACT)
    assert m["a"][0] == pytest.approx(1 / 61 + 1 / 63, **EXACT)
    assert m["d"][0] == pytest.approx(1 / 62, **EXACT)
    assert m["c"][0] == pytest.approx(1 / 63, **EXACT)
    assert m["b"][1] == {"bm25": 2, "vector": 1}
    assert m["a"][1] == {"bm25": 1, "vector": 3}


def test_doc_only_in_one_list_has_null_rank_for_the_other():
    m = as_map(rrf_fuse({"bm25": ["x"], "vector": ["y", "z"]}, k=60))
    assert m["x"] == (pytest.approx(1 / 61, **EXACT), {"bm25": 1, "vector": None})
    assert m["z"] == (pytest.approx(1 / 62, **EXACT), {"bm25": None, "vector": 2})


def test_ties_are_broken_by_best_rank_then_key():
    # p·q 동점(1/61+1/62), 최고 순위도 둘 다 1 → 키 오름차순
    fused = rrf_fuse({"bm25": ["q", "p"], "vector": ["p", "q"]}, k=60)
    assert [f.key for f in fused] == ["p", "q"]
    assert fused[0].score == pytest.approx(fused[1].score, **EXACT)
    # 한쪽 1위끼리 동점 → 키 오름차순(입력 순서와 무관)
    assert [f.key for f in rrf_fuse({"bm25": ["y"], "vector": ["x"]}, k=60)] == ["x", "y"]
    # 동점이지만 최고 순위가 다름: m=(2,2) → 2/(k+2), n=(1,None)·o 없음 … k=0 에서 m=1.0, n=1.0
    fused = rrf_fuse({"bm25": ["n", "m"], "vector": ["o", "m"]}, k=0)
    s = as_map(fused)
    assert s["m"][0] == pytest.approx(1.0, **EXACT) and s["n"][0] == pytest.approx(1.0, **EXACT)
    assert [f.key for f in fused][:3] == ["n", "o", "m"]  # 최고 순위 1(n·o) 이 2(m) 보다 앞


def test_k_changes_scores_and_order():
    lists = {"bm25": ["A", "B", "C"], "vector": ["D", "E", "B"]}
    # B = (2, 3)
    m0 = as_map(rrf_fuse(lists, k=0))
    assert m0["A"][0] == pytest.approx(1.0, **EXACT)
    assert m0["B"][0] == pytest.approx(1 / 2 + 1 / 3, **EXACT)
    assert [f.key for f in rrf_fuse(lists, k=0)][0] == "A"  # k=0: A(1.0) > B(0.833)
    m60 = as_map(rrf_fuse(lists, k=60))
    assert m60["B"][0] == pytest.approx(1 / 62 + 1 / 63, **EXACT)
    assert [f.key for f in rrf_fuse(lists, k=60)][0] == "B"  # k=60: B(0.0320) > A(0.0164)
    m10 = as_map(rrf_fuse(lists, k=10))
    assert m10["E"][0] == pytest.approx(1 / 12, **EXACT)


def test_duplicate_in_one_list_counts_first_rank_only():
    m = as_map(rrf_fuse({"bm25": ["a", "a", "b"], "vector": []}, k=60))
    assert m["a"] == (pytest.approx(1 / 61, **EXACT), {"bm25": 1, "vector": None})
    assert m["b"][1]["bm25"] == 3  # 원래 위치 순위 유지


def test_empty_and_invalid():
    assert rrf_fuse({"bm25": [], "vector": []}) == []
    with pytest.raises(ValueError):
        rrf_fuse({"bm25": ["a"]}, k=-1)


def test_rrf_k_from_env(monkeypatch):
    from retrieval_service.config import Settings

    monkeypatch.delenv("RRF_K", raising=False)
    assert Settings.from_env().rrf_k == 60
    monkeypatch.setenv("RRF_K", "10")
    assert Settings.from_env().rrf_k == 10
