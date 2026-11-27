"""실연동 검증 — 떠 있는 retrieval-service 에 실제 요청을 보내 결과를 표로 출력한다(단위 테스트와 별개, 기본 실행 안 함).

사용:
  uv run python scripts/live_check.py --base-url http://localhost:8091
  uv run python scripts/live_check.py --base-url http://localhost:8091 --skip-ingest

확인 항목:
  1) GET /healthz — status ok
  2) POST /ingest/seed 2회 — 200, 두 번의 건수가 같음(멱등)
  3) POST /search/hybrid "여름 린넨 셔츠 할인" — hits ≥ 3, 각 hit 에 source, degraded 값 표시
  4) POST /search/graph "린넨 셔츠에 적용되는 프로모션" — facts 의 path 가 1개 이상
종료 코드: 모두 OK 면 0, 아니면 1.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid

import httpx

HYBRID_Q = "여름 린넨 셔츠 할인"
GRAPH_Q = "린넨 셔츠에 적용되는 프로모션"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--skip-ingest", action="store_true")
    ap.add_argument("--at", default="2026-11-14T12:00:00+09:00", help="graph 판정 시각(고정 시계)")
    ap.add_argument("--timeout", type=float, default=300.0)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")
    rid = f"live-{uuid.uuid4().hex[:8]}"
    rows: list[tuple[str, bool, str]] = []
    c = httpx.Client(timeout=a.timeout, headers={"X-Request-Id": rid})

    def step(name, fn):
        try:
            ok, detail = fn()
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {str(e)[:200]}"
        rows.append((name, ok, detail))

    def healthz():
        r = c.get(f"{base}/healthz")
        return r.status_code == 200 and r.json().get("status") == "ok", f"HTTP {r.status_code} {r.text[:200]}"

    step("GET /healthz", healthz)

    if not a.skip_ingest:
        results = []

        def ingest():
            r = c.post(f"{base}/ingest/seed")
            results.append(r.json() if r.status_code == 200 else None)
            return r.status_code == 200, f"HTTP {r.status_code} {r.text[:300]}"

        step("POST /ingest/seed (1)", ingest)
        step("POST /ingest/seed (2)", ingest)
        step("ingest 멱등(1회차 = 2회차)",
             lambda: (len(results) == 2 and results[0] is not None and results[0] == results[1], json.dumps(results, ensure_ascii=False)))

    def hybrid():
        r = c.post(f"{base}/search/hybrid", json={"query": HYBRID_Q, "top_k": 5})
        if r.status_code != 200:
            return False, f"HTTP {r.status_code} {r.text[:200]}"
        b = r.json()
        hits = b.get("hits", [])
        ok = len(hits) >= 3 and all(h.get("source") for h in hits)
        brief = [(h["chunk_id"], round(h["score"], 5), h.get("bm25_rank"), h.get("vector_rank"), h["source"]) for h in hits]
        return ok, f"degraded={b.get('degraded')} hits={len(hits)} {json.dumps(brief, ensure_ascii=False)}"

    step(f"POST /search/hybrid '{HYBRID_Q}' hits≥3·source", hybrid)

    def graph():
        r = c.post(f"{base}/search/graph", json={"query": GRAPH_Q, "at": a.at})
        if r.status_code != 200:
            return False, f"HTTP {r.status_code} {r.text[:200]}"
        b = r.json()
        paths = [f["path"] for f in b.get("facts", []) if f.get("path")]
        brief = [(f["object"], f.get("properties", {}).get("status")) for f in b.get("facts", [])]
        return len(paths) >= 1, f"template={b.get('template')} entities={[e.get('id') for e in b.get('entities', [])]} paths={len(paths)} {brief}"

    step(f"POST /search/graph '{GRAPH_Q}' path≥1", graph)

    print(f"\nrequestId = {rid}\n")
    print("| 확인 | 결과 | 값 |\n|---|---|---|")
    for name, ok, detail in rows:
        print(f"| {name} | {'OK' if ok else 'FAIL'} | {detail.replace('|', '/')} |")
    return 0 if all(ok for _, ok, _ in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
