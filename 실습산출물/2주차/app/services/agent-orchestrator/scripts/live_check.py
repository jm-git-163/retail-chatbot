"""실연동 검증 — 떠 있는 agent-orchestrator 에 S1~S4 대표 질문을 1개씩 보내 결과를 표로 출력한다(단위 테스트와 별개, 기본 실행 안 함).

전제: agent-orchestrator·ai-gateway·retrieval-service(색인 완료)·catalog-service 가 떠 있어야 한다.
사용:
  uv run python scripts/live_check.py --base-url http://localhost:8090
  (클러스터 안 주소를 포트 포워딩: kubectl -n app port-forward svc/agent-orchestrator 8090:8090)
표 열: 시나리오 · agent 이벤트 노드(순서) · citation 유무(개수) · done 종료 여부(또는 error 코드) · 소요 시간(TTFT·전체).
판정: 노드 경로에 기대 워커가 있고, done 으로 끝나고, (needs_check 가 아니면) citation ≥ 1 이면 OK.
종료 코드: 모두 OK 면 0, 아니면 1. 실행하지 않았으면 결과를 PASS 로 적지 않는다(R-6).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid

import httpx

CASES = [
    ("S1", "product_agent", {"message": "여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘", "user_type": "customer"}),
    ("S2", "promo_agent", {"message": "린넨 레귤러 셔츠에 적용되는 할인 있어?", "user_type": "customer"}),
    ("S3", "faq_agent", {"message": "온라인에서 산 걸 매장에서 반품할 수 있어?", "user_type": "customer"}),
    ("S4", "copywriter_agent", {"message": "P-1023 린넨 레귤러 셔츠, 진행 중인 할인 넣어서 인스타 캡션 3개 써 줘",
                                "user_type": "marketer", "channel": "instagram", "tone": "산뜻"}),
]


def run_case(client: httpx.Client, base: str, sid: str, body: dict) -> dict:
    rid = f"live-{sid}-{uuid.uuid4().hex[:6]}"
    t0 = time.perf_counter()
    ttft, nodes, cits, end, done = None, [], 0, None, {}
    with client.stream("POST", f"{base}/agent/stream", json={"conversation_id": f"live-{sid}", **body},
                       headers={"X-Request-Id": rid}) as r:
        if r.status_code != 200:
            return {"rid": rid, "nodes": [], "cits": 0, "end": f"HTTP {r.status_code}", "done": {}, "ttft": None,
                    "total": time.perf_counter() - t0}
        for line in r.iter_lines():
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            t = ev.get("type")
            if t == "agent" and (not nodes or nodes[-1] != ev["node"]):
                nodes.append(ev["node"])
            elif t == "token" and ttft is None:
                ttft = time.perf_counter() - t0
            elif t == "citation":
                cits += 1
            elif t == "done":
                end, done = "done", ev
            elif t == "error":
                end, done = f"error {ev.get('code')}", ev
    return {"rid": rid, "nodes": nodes, "cits": cits, "end": end or "끊김(종료 이벤트 없음)", "done": done, "ttft": ttft,
            "total": time.perf_counter() - t0}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # Windows 콘솔(cp949)에서도 표가 깨지지 않게
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")
    rows, all_ok = [], True
    with httpx.Client(timeout=a.timeout) as c:
        try:
            h = c.get(f"{base}/healthz")
            print(f"healthz: HTTP {h.status_code} {h.text[:200]}")
        except httpx.HTTPError as e:
            print(f"healthz: 연결 실패 {type(e).__name__} — 실연동 검증을 실행하지 못함")
            return 1
        for sid, worker, body in CASES:
            try:
                res = run_case(c, base, sid, body)
            except httpx.HTTPError as e:
                res = {"rid": "-", "nodes": [], "cits": 0, "end": f"연결 오류 {type(e).__name__}", "done": {}, "ttft": None, "total": 0.0}
            d = res["done"]
            ok = (worker in res["nodes"] and res["end"] == "done" and d.get("intent") == sid
                  and (res["cits"] >= 1 or d.get("needs_check") is True))
            all_ok &= ok
            rows.append((sid, " → ".join(res["nodes"]), f"{'있음' if res['cits'] else '없음'}({res['cits']})",
                         f"{res['end']} intent={d.get('intent')} needs_check={d.get('needs_check')}",
                         f"TTFT {res['ttft']:.1f}s / 전체 {res['total']:.1f}s" if res["ttft"] is not None else f"전체 {res['total']:.1f}s",
                         "OK" if ok else "NG", res["rid"]))
    print("\n| 시나리오 | agent 노드 | citation | 종료 | 소요 | 판정 | X-Request-Id |\n|---|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    print(f"\n종합: {'OK' if all_ok else 'NG'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
