"""RRF(Reciprocal Rank Fusion) — score(d) = Σ_r 1 / (k + rank_r(d)), rank 는 1부터(ADR-002, retrieval.yaml)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Fused:
    key: str
    score: float
    ranks: dict[str, int | None] = field(default_factory=dict)


def rrf_fuse(rankings: dict[str, list[str]], k: int = 60) -> list[Fused]:
    """rankings = {검색기 이름: 순위대로 정렬한 키 목록}. 같은 목록에 같은 키가 또 나오면 첫 순위만 쓴다.

    정렬: 점수 내림차순 → 동점이면 가장 좋은(작은) 순위 → 키 오름차순(결정적).
    """
    if k < 0:
        raise ValueError("k must be >= 0")
    names = list(rankings)
    acc: dict[str, Fused] = {}
    for name in names:
        seen: set[str] = set()
        for rank, key in enumerate(rankings[name], start=1):
            if key in seen:
                continue
            seen.add(key)
            f = acc.setdefault(key, Fused(key=key, score=0.0, ranks={n: None for n in names}))
            f.score += 1.0 / (k + rank)
            f.ranks[name] = rank
    return sorted(
        acc.values(),
        key=lambda f: (-f.score, min(r for r in f.ranks.values() if r is not None), f.key),
    )
