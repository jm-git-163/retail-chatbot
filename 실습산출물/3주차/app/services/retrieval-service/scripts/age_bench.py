"""W3-P8-01 G3 — AGE 템플릿 4종 지연 측정(시드 그래프, 템플릿마다 모든 대상 ID × 반복).

사용: AGE_TEST_HOST=127.0.0.1 AGE_TEST_PORT=15432 AGE_TEST_PASSWORD=<임시값> uv run python scripts/age_bench.py [--repeat 20]
test_age.py live 시험이 만든 그래프(retail_graph_test)를 그대로 읽는다(먼저 시험을 돌릴 것). 결과 JSON 한 줄.
로컬 컨테이너 수치라 Azure(B1ms·네트워크 왕복)와 다르다 — 운영 판정은 클라우드 실측(V8)으로 다시 한다.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from retrieval_service.chunking import load_graph_seed  # noqa: E402
from retrieval_service.stores_age import AgeGraphStore, load_age_statements  # noqa: E402

APP = Path(__file__).resolve().parents[3]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


async def main(repeat: int) -> dict:
    store = AgeGraphStore(os.environ["AGE_TEST_HOST"], int(os.environ.get("AGE_TEST_PORT", "15432")), "postgres", "postgres",
                          "retail_graph_test", 10.0, password=os.environ.get("AGE_TEST_PASSWORD", ""))
    stmts = load_age_statements(APP / "platform" / "data")
    rows = load_graph_seed(APP / "data" / "seed")
    targets = {
        "product_promotions": ("pid", [r["id"] for r in rows["ingest_products"]]),
        "category_promotions": ("cid", [r["id"] for r in rows["ingest_categories"]]),
        "product_co_purchase": ("pid", [r["id"] for r in rows["ingest_products"]]),
        "brand_stores": ("bid", [r["id"] for r in rows["ingest_brands"]]),
    }
    out = {}
    try:
        for name, (param, ids) in targets.items():
            ms = []
            for _ in range(repeat):
                for i in ids:
                    p = {param: i}
                    if name.endswith("promotions"):
                        p["at"] = "2026-11-14T12:00:00+09:00"
                    t = time.perf_counter()
                    await store.run(stmts[name], p)
                    ms.append((time.perf_counter() - t) * 1000)
            out[name] = {"n": len(ms), "p50_ms": round(statistics.median(ms), 2), "p95_ms": round(pct(ms, 95), 2),
                         "max_ms": round(max(ms), 2)}
    finally:
        await store.close()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=20)
    a = ap.parse_args()
    loop = asyncio.SelectorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    print(json.dumps(loop.run_until_complete(main(a.repeat)), ensure_ascii=False))
