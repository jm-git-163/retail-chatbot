"""W2-P1-01 빠른 품질 측정(미니 세트 20문항) — 기준선 측정용.

채팅 API(`POST {base}/api/chat/stream`, SSE)를 호출해 답변·근거(citation)·에이전트(agent 이벤트)·첫 토큰 지연을 수집하고
아래 지표를 계산한다. 표준 라이브러리만 쓴다(어느 Python 3.12 에서나 실행).

| 지표 | 정의 |
|---|---|
| 정답도 | LLM 심사(chat-large) 1~5 → (s-1)/4. 기대 답 요지 대비 핵심 사실·조건 충족 |
| 근거성 | LLM 심사 1~5 → (s-1)/4. 답변의 사실 주장이 '표시된 근거(citation)'로 뒷받침되는 정도 |
| Recall@5 | 기대 근거 문서(문서 단위) 중 상위 5개 근거에 들어온 비율. 기대 근거가 없는 문항(답 없음 문항)은 제외 |
| 툴 일치율 | 기대 에이전트 노드가 실행되었고(agent 이벤트) done.intent 가 기대 시나리오와 같으면 1 |
| 첫 토큰 p95 | 요청 전송 → 첫 token 이벤트 수신(ms), nearest-rank p95 |

Recall@5 의 '상위 5개 근거'는 기본값으로 응답의 citation 이벤트 순서다(critic 을 통과해 표시된 근거 — 검색 원결과가 아님).
`--retrieval-url` 을 주면 retrieval-service `/search/hybrid`(top_k=5)를 직접 호출한 검색 Recall@5 도 함께 계산한다.

심사 모델은 생성 모델과 같은 chat-large 별칭 → 자기 선호 편향 가능성이 있다(리포트에 명시).
비밀 값(LITELLM_MASTER_KEY)은 환경 변수에서만 읽고 출력·저장하지 않는다(R-3).

사용:
  python app/eval/quick_eval.py --base-url http://localhost:8080 --judge-url http://localhost:4000 \
      --out-root P1_기획/quick-eval [--run-ts 2611151530] [--retrieval-url http://localhost:8000]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

AGENT_FOR = {"S1": "product_agent", "S2": "promo_agent", "S3": "faq_agent", "S4": "copywriter_agent"}
CAUSES = ("데이터 부족", "검색 실패", "생성 오류", "라우팅 오류")
PASS_SCORE = 4          # 심사 4 이상이면 통과(정규화 0.75)
ID_RE = re.compile(r"(?:PR-\d{4}-\d{2}[A-Z]?|POL-[A-Z]+(?:-[A-Z]+)*|FAQ-\d{2}|BG-[A-Z]+|P-\d{4})")


# ---------------------------------------------------------------- 수집
def parse_sse(lines) -> list[dict]:
    """SSE 줄 반복자 → [{event, data(dict|str), t}] . ':' 주석(ping)은 버린다. t 는 수신 시각(perf_counter)."""
    events, ev, data = [], None, []
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if line == "":
            if data or ev:
                payload = "\n".join(data)
                try:
                    obj: Any = json.loads(payload)
                except ValueError:
                    obj = payload
                name = ev or (obj.get("type") if isinstance(obj, dict) else None) or "message"
                events.append({"event": name, "data": obj, "t": time.perf_counter()})
            ev, data = None, []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            ev = value
        elif field == "data":
            data.append(value)
    if data or ev:                                   # 마지막 빈 줄 없이 끝난 프레임
        payload = "\n".join(data)
        try:
            obj = json.loads(payload)
        except ValueError:
            obj = payload
        events.append({"event": ev or "message", "data": obj, "t": time.perf_counter()})
    return events


def assemble(events: list[dict]) -> dict:
    """이벤트 → 답변 텍스트(reset 반영)·근거·에이전트·done/error."""
    plain: list[tuple[int, str]] = []
    variants: dict[int, list[tuple[int, str]]] = {}
    citations, agents, done, error = [], [], None, None
    for e in events:
        d = e["data"] if isinstance(e["data"], dict) else {}
        name = e["event"]
        if name == "token":
            v = d.get("variant")
            (variants.setdefault(int(v), []) if v else plain).append((int(d.get("seq", 0)), str(d.get("text", ""))))
        elif name == "reset":
            v = d.get("variant")
            if v:
                variants[int(v)] = []
            else:
                plain, variants = [], {}
        elif name == "citation":
            citations.append({k: d.get(k) for k in ("id", "kind", "title", "source", "snippet", "card", "path") if d.get(k) is not None})
        elif name == "agent":
            agents.append({k: d.get(k) for k in ("node", "status", "intent") if d.get(k) is not None})
        elif name == "done":
            done = d
        elif name == "error":
            error = d
    text = "".join(t for _, t in sorted(plain, key=lambda x: x[0]))
    var_text = {k: "".join(t for _, t in sorted(v, key=lambda x: x[0])) for k, v in sorted(variants.items())}
    if var_text:
        text = (text + "\n" if text else "") + "\n".join(f"[안 {k}] {v}" for k, v in var_text.items())
    return {"answer": text, "variants": var_text, "citations": citations, "agents": agents, "done": done, "error": error}


def call_chat(base_url: str, item: dict, timeout: float) -> dict:
    body = {"conversation_id": None, "message": item["message"], "user_type": item["user_type"]}
    for k in ("channel", "tone", "length"):
        if item.get(k):
            body[k] = item[k]
    req = urllib.request.Request(base_url.rstrip("/") + "/api/chat/stream", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                                          "X-Request-Id": f"qe-{item['id']}-{int(time.time())}"}, method="POST")
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = resp.status
        events = parse_sse(resp)
    t_end = time.perf_counter()
    out = assemble(events)
    first_tok = next((e["t"] for e in events if e["event"] == "token"), None)
    out.update(http_status=status, n_events=len(events),
               ttft_ms=round((first_tok - t0) * 1000, 1) if first_tok else None,
               total_ms=round((t_end - t0) * 1000, 1))
    if out["error"]:
        raise RuntimeError(f"error 이벤트: {out['error'].get('code')} {out['error'].get('message')}")
    if not out["done"]:
        raise RuntimeError("done 이벤트 없이 스트림 종료")
    return out


def collect(base_url: str, item: dict, timeout: float) -> dict:
    """1회 + 재시도 1회. 두 번 다 실패하면 status='실패'."""
    errors = []
    for attempt in (1, 2):
        try:
            r = call_chat(base_url, item, timeout)
            r.update(status="수집", attempts=attempt, errors=errors)
            return r
        except (urllib.error.URLError, OSError, RuntimeError, ValueError) as ex:
            errors.append(f"시도{attempt}: {type(ex).__name__}: {ex}")
    return {"status": "실패", "attempts": 2, "errors": errors, "answer": "", "variants": {}, "citations": [], "agents": [],
            "done": None, "error": None, "ttft_ms": None, "total_ms": None}


# ---------------------------------------------------------------- 지표
def norm_doc(ref: str) -> set[str]:
    """근거 ID → 문서 단위 ID 집합. POL-OMNI#제1조 → POL-OMNI, BG-TONE#forbidden → BG-TONE, P-1023~2 → P-1023,
    그래프 G:P-1023>PR-2026-11D → {P-1023, PR-2026-11D}."""
    if not ref:
        return set()
    if ref.startswith("G:"):
        return set(ID_RE.findall(ref))
    base = re.split(r"[#~]", ref, maxsplit=1)[0]
    return {base}


HYBRID_INDEXED = re.compile(r"^(POL-|FAQ-|BG-|P-\d)")   # retrieval-service kb 색인 대상(정책·FAQ·브랜드 가이드·상품). 프로모션 PR-* 은 색인 대상 아님


def indexable(refs: list[str]) -> list[str]:
    return [r for r in refs if HYBRID_INDEXED.match(r)]


def recall_at_k(expected: list[str], ranked_ids: list[str], k: int = 5) -> float | None:
    if not expected:
        return None
    top: set[str] = set()
    for rid in ranked_ids[:k]:
        top |= norm_doc(rid)
    return sum(1 for e in expected if e in top) / len(expected)


def tool_match(item: dict, r: dict) -> int | None:
    if r["status"] != "수집":
        return None
    nodes = {a.get("node") for a in r["agents"]}
    intent = (r["done"] or {}).get("intent")
    return int(item["expected_agent"] in nodes and intent == item["expected_intent"])


def percentile(values: list[float], p: float) -> float | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    rank = max(1, math.ceil(p / 100 * len(v)))     # nearest-rank
    return v[rank - 1]


def mean(values) -> float | None:
    v = [x for x in values if x is not None]
    return round(sum(v) / len(v), 4) if v else None


# ---------------------------------------------------------------- 심사
JUDGE_SYS = "너는 리테일 챗봇 응답을 채점하는 엄격한 심사관이다. 반드시 JSON 한 줄 {\"score\": 1~5 정수, \"reason\": \"한두 문장\"} 만 출력한다."

CORRECT_TMPL = """[채점 항목] 정답도 — 시스템 답변이 '기대 답 요지'의 핵심 사실·조건(상품 ID, 가격, 할인율, 기간, 채널, 가능 여부, 거절/확인 불가 여부)을 맞게 담았는가.
5=핵심 사실 모두 일치·틀린 사실 없음 / 4=사소한 누락만 / 3=일부 핵심 누락 또는 경미한 오류 / 2=핵심 사실 상당수 틀림 / 1=무관·반대·지어낸 내용·빈 답.
기대 답 요지에 '없음/확인 불가'가 기대되면 그렇게 답한 경우만 4~5점.

[질문] {question}
[기대 답 요지] {expected}
[시스템 답변]
{answer}"""

GROUND_TMPL = """[채점 항목] 근거성 — 시스템 답변의 사실 주장(가격·할인율·기간·조건·정책 내용)이 아래 '표시된 근거'로 뒷받침되는가. 근거 밖 사실을 지어냈으면 감점.
5=모든 사실 주장이 근거로 확인됨 / 4=대부분 확인, 사소한 미확인 1개 / 3=일부 주장이 근거 없음 / 2=핵심 주장이 근거 없음·근거와 모순 / 1=근거 없이 지어냄 또는 근거와 정반대.
사실 주장 없이 '확인 불가·상담원 안내'만 했다면 5점. 답이 비어 있으면 1점.

[질문] {question}
[표시된 근거]
{evidence}
[시스템 답변]
{answer}"""


def evidence_text(citations: list[dict]) -> str:
    if not citations:
        return "(근거 없음)"
    rows = []
    for c in citations:
        bits = [f"{c.get('id')} ({c.get('kind')}) {c.get('title', '')}"]
        if c.get("source"):
            bits.append(f"출처: {c['source']}")
        if c.get("card"):
            bits.append("카드: " + json.dumps(c["card"], ensure_ascii=False))
        if c.get("snippet"):
            bits.append("발췌: " + c["snippet"])
        if c.get("path"):
            bits.append("경로: " + " → ".join(c["path"]))
        rows.append(" | ".join(bits))
    return "\n".join(f"- {r}" for r in rows)


class Judge:
    def __init__(self, url: str, model: str, key: str | None, timeout: float):
        self.url, self.model, self.key, self.timeout = url.rstrip("/") + "/v1/chat/completions", model, key, timeout

    def score(self, prompt: str) -> dict:
        body = {"model": self.model, "temperature": 0, "messages": [{"role": "system", "content": JUDGE_SYS},
                                                                     {"role": "user", "content": prompt}]}
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        last = ""
        for attempt in (1, 2):                       # 파싱·호출 실패 시 1회 재시도
            try:
                req = urllib.request.Request(self.url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                             headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                m = re.search(r"\{.*\}", content, re.S)
                obj = json.loads(m.group(0)) if m else {}
                s = int(obj.get("score"))
                if 1 <= s <= 5:
                    return {"score": s, "norm": round((s - 1) / 4, 4), "reason": str(obj.get("reason", ""))[:300],
                            "model": data.get("model"), "attempts": attempt}
                last = f"범위 밖 점수: {content[:120]}"
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as ex:
                last = f"{type(ex).__name__}: {ex}"
        return {"score": None, "norm": None, "reason": f"심사 실패: {last}"[:300], "model": None, "attempts": 2}


# ---------------------------------------------------------------- 원인 추정
SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"


def seed_ids() -> set[str]:
    ids: set[str] = set()
    for f in ("products", "promotions", "policy_docs", "faqs", "brand_guide"):
        p = SEED_DIR / f"{f}.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            ids |= {x["id"] for x in (d if isinstance(d, list) else [d])}
    return ids


def classify(item: dict, row: dict, seeds: set[str] | None = None) -> str:
    """1차 자동 원인 추정(규칙 순서: 라우팅 → 데이터 → 검색 → 생성). 최종 판정은 리포트에서 사람이 트레이스로 재확인한다.
    - 라우팅 오류: 기대 에이전트 미실행 또는 intent 불일치
    - 데이터 부족: 기대 근거 ID 가 시드에 없음(정답에 필요한 데이터 자체가 없음)
    - 검색 실패: 트레이스상 에이전트 검색 단계 근거 0건(trace_evidence_max == 0). 트레이스가 없으면 표시 근거·검색 Recall 둘 다 미달
    - 생성 오류: 근거는 모였는데 답이 틀림·빈 답·근거 밖 생성(critic 탈락 포함)"""
    if row["tool_match"] == 0:
        return "라우팅 오류"
    seeds = seed_ids() if seeds is None else seeds
    if seeds and any(r not in seeds for r in item["expected_refs"]):
        return "데이터 부족"
    ev = row.get("trace_evidence_max")
    if ev is not None:
        if ev == 0:
            return "검색 실패"
    else:
        rec, rret = row["recall_at5"], row["recall_at5_retrieval"]
        if rec is not None and rec < 1.0 and (rret is None or rret < 1.0):
            return "검색 실패"
    return "생성 오류"


def trace_summary(log_path: Path, request_ids: dict[str, str]) -> dict[str, dict]:
    """agent-orchestrator JSON 로그 → 문항별 트레이스 요약. requestId 가 그 문항 응답의 done.request_id 와
    '정확히 같은' 줄만 쓴다(같은 문항의 다른 요청 — 스모크·재시도 — 이 섞이지 않게)."""
    rid_to_q = {rid: q for q, rid in request_ids.items() if rid}
    out: dict[str, dict] = {q: {"request_id": rid, "search_stages": [], "search_model_errors": [], "model_calls": {}}
                            for q, rid in request_ids.items() if rid}
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("{"):
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        q = rid_to_q.get(str(r.get("requestId") or ""))
        if not q:
            continue
        msg, s = r.get("msg"), out[q]
        if msg == "search_stage":
            errs = json.loads(r.get("tool_errors") or "[]")
            s["search_stages"].append({"evidence": int(r.get("evidence") or 0), "tool_calls": r.get("tool_calls"),
                                       "outcome": r.get("outcome"), "errors": [f"{e.get('tool')}:{e.get('code', '')}" for e in errs]})
        elif msg == "search_model_error":
            s["search_model_errors"].append(str(r.get("error") or r.get("error_type") or r.get("exc") or "search_model_error"))
        elif msg == "model_call":
            k = f"{r.get('role')}/{r.get('alias')}/{r.get('outcome')}"
            s["model_calls"][k] = s["model_calls"].get(k, 0) + 1
    for s in out.values():
        s["evidence_max"] = max((x["evidence"] for x in s["search_stages"]), default=None)
    return out


def trace_evidence(log_path: Path, request_ids: dict[str, str]) -> dict[str, int]:
    """문항별 search_stage evidence 최댓값(검색 단계 로그가 없는 문항은 빠진다)."""
    return {q: s["evidence_max"] for q, s in trace_summary(log_path, request_ids).items() if s["evidence_max"] is not None}


# ---------------------------------------------------------------- 기대 근거 동치(정책 ↔ FAQ)
def equivalents() -> dict[str, set[str]]:
    """faqs.json related_policy_ids 로 정책 ↔ FAQ 동치. 같은 사실을 담은 FAQ 가 검색되면 그 정책도 맞힌 것으로 본다(양방향)."""
    eq: dict[str, set[str]] = {}
    p = SEED_DIR / "faqs.json"
    if p.exists():
        for f in json.loads(p.read_text(encoding="utf-8")):
            for pol in f.get("related_policy_ids", []):
                eq.setdefault(f["id"], set()).add(pol)
                eq.setdefault(pol, set()).add(f["id"])
    return eq


def recall_at_k_equiv(expected: list[str], ranked_ids: list[str], eq: dict[str, set[str]], k: int = 5) -> float | None:
    if not expected:
        return None
    top: set[str] = set()
    for rid in ranked_ids[:k]:
        top |= norm_doc(rid)
    groups = equiv_groups(expected, eq)
    return sum(1 for g in groups if any(e in top or (eq.get(e, set()) & top) for e in g)) / len(groups)


def equiv_groups(expected: list[str], eq: dict[str, set[str]]) -> list[set[str]]:
    """기대 근거끼리 서로 동치면 한 묶음으로 센다(같은 사실을 두 번 세지 않게). 예: [POL-DEFECT, FAQ-08] → 1묶음."""
    groups: list[set[str]] = []
    for e in expected:
        linked = [g for g in groups if e in set().union(*(eq.get(x, set()) for x in g)) or (eq.get(e, set()) & g)]
        merged = {e}.union(*linked) if linked else {e}
        groups = [g for g in groups if g not in linked] + [merged]
    return groups


ABSTAIN_PREFIX = "확인할 수 없습니다"


BOILERPLATE = (re.compile(r"일부 내용은 확인이 필요해 안내하지 못했어요\.?"), re.compile(r"상담원 연결:.*$", re.S),
               re.compile(r"^확인할 수 없습니다\.?"))


def is_factual(row: dict) -> bool:
    """사실 답변(정본 용어집: 수치·가능 여부를 단정) 근사 — 시스템 고정 안내 문구(무응답·확인 필요·상담원 연결)를 지운 뒤
    글자(한글·영문·숫자)가 남는 답만 사실 답변으로 센다. 예: S2-04 '.일부 내용은 확인이 필요해…' → 사실 답변 아님."""
    a = (row.get("answer") or "").strip()
    if a.startswith(ABSTAIN_PREFIX):
        return False
    for p in BOILERPLATE:
        a = p.sub("", a)
    return bool(re.search(r"[0-9A-Za-z가-힣]", a))


def invalid_citations(row: dict, seeds: set[str]) -> list[str]:
    """NFR-08 '존재하지 않는 근거 0건' — citation ID 를 문서 단위로 풀어 시드에 없는 것."""
    bad = []
    for c in row.get("citations") or []:
        ids = norm_doc(c.get("id") or "")
        if not ids or any(i not in seeds for i in ids):
            bad.append(c.get("id"))
    return bad


def is_failure(row: dict) -> bool:
    if row["status"] != "수집":
        return False                                  # 수집 실패는 별도 집계(품질 실패와 섞지 않음)
    c, g = row["judge_correctness"]["score"], row["judge_groundedness"]["score"]
    return (row["tool_match"] == 0 or (c is not None and c < PASS_SCORE) or (g is not None and g < PASS_SCORE))


def severity(row: dict) -> float:
    c = row["judge_correctness"]["norm"]
    g = row["judge_groundedness"]["norm"]
    rec = row["recall_at5"]
    parts = [x for x in (c, g, rec, row["tool_match"]) if x is not None]
    return sum(parts) / len(parts) if parts else 0.0


# ---------------------------------------------------------------- 실행
def retrieval_hits(url: str, query: str, timeout: float) -> list[str] | None:
    try:
        req = urllib.request.Request(url.rstrip("/") + "/search/hybrid", data=json.dumps({"query": query, "top_k": 5}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [h.get("chunk_id") or h.get("doc_id") for h in data.get("hits", [])]
    except (urllib.error.URLError, OSError, ValueError):
        return None


def load_set(path: Path) -> list[dict]:
    items = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for it in items:
        assert it["expected_agent"] == AGENT_FOR[it["scenario"]], it["id"]
    return items


def run(args) -> int:
    run_ts = args.run_ts or datetime.now().strftime("%y%m%d%H%M")
    out_dir = Path(args.out_root) / run_ts
    out_dir.mkdir(parents=True, exist_ok=True)
    items = load_set(Path(args.set))[: args.limit or None]
    key = os.environ.get(args.judge_key_env) or None
    judge = None if args.no_judge else Judge(args.judge_url, args.judge_model, key, args.judge_timeout)

    rows, eq = [], equivalents()
    SEEDS.update(seed_ids())
    res_path = out_dir / "results.jsonl"
    with res_path.open("w", encoding="utf-8", newline="\n") as fh:
        for it in items:
            r = collect(args.base_url, it, args.timeout)
            cited = [c.get("id") for c in r["citations"] if c.get("id")]
            ret_ids = retrieval_hits(args.retrieval_url, it["message"], args.timeout) if args.retrieval_url else None
            row = {"id": it["id"], "scenario": it["scenario"], "message": it["message"], **{k: r[k] for k in (
                "status", "attempts", "errors", "answer", "variants", "citations", "agents", "done", "ttft_ms", "total_ms")},
                "expected_refs": it["expected_refs"], "expected_agent": it["expected_agent"],
                "cited_ids_top5": cited[:5], "retrieval_ids_top5": (ret_ids or [])[:5] if ret_ids is not None else None,
                "tool_match": tool_match(it, r)}
            empty = {"score": None, "norm": None, "reason": "미심사", "model": None, "attempts": 0}
            if judge and r["status"] == "수집":
                row["judge_correctness"] = judge.score(CORRECT_TMPL.format(question=it["message"], expected=it["expected_answer"], answer=r["answer"] or "(빈 답)"))
                row["judge_groundedness"] = judge.score(GROUND_TMPL.format(question=it["message"], evidence=evidence_text(r["citations"]), answer=r["answer"] or "(빈 답)"))
            else:
                row["judge_correctness"], row["judge_groundedness"] = dict(empty), dict(empty)
            score_row(it, row, eq)
            rows.append(row)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"[{it['id']}] {row['status']} ttft={row['ttft_ms']} 정답도={row['judge_correctness']['score']} "
                  f"근거성={row['judge_groundedness']['score']} R@5={row['recall_at5']} 툴={row['tool_match']}", flush=True)

    metrics = summarize(rows, items, args, run_ts, key is not None)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(metrics["overall"], ensure_ascii=False))
    print(f"결과: {out_dir}")
    return 0 if metrics["overall"]["collected"] == len(items) else 2


SEEDS: set[str] = set()


def score_row(it: dict, row: dict, eq: dict[str, set[str]]) -> dict:
    """한 문항의 Recall(엄격·동치)·실패·원인을 계산해 row 에 채운다(run·recompute 공용)."""
    cited = [c.get("id") for c in row["citations"] if c.get("id")]
    col = row["status"] == "수집"
    ret = row.get("retrieval_ids_top5")
    row["recall_at5"] = recall_at_k(it["expected_refs"], cited) if col else None
    row["recall_at5_equiv"] = recall_at_k_equiv(it["expected_refs"], cited, eq) if col else None
    row["recall_at5_retrieval"] = recall_at_k(indexable(it["expected_refs"]), ret) if ret is not None else None
    row["recall_at5_retrieval_equiv"] = recall_at_k_equiv(indexable(it["expected_refs"]), ret, eq) if ret is not None else None
    row["factual"] = is_factual(row) if col else None
    row["invalid_citations"] = invalid_citations(row, SEEDS) if col else []
    row["failure"] = is_failure(row)
    row["cause"] = classify(it, row) if row["failure"] else None
    return row


def check_cause_final(final: dict, rows: list[dict]) -> dict:
    """사람 검토 원인 파일(cause_final.json: {"cases": [{"id", "cause", "auto", "reason"}]}) 검사 — 실패 문항과 1:1, 원인 4종, 합계 = 실패 수."""
    cases = final.get("cases", [])
    fail_ids = sorted(r["id"] for r in rows if r["failure"])
    ids = sorted(c["id"] for c in cases)
    auto = {r["id"]: r["cause"] for r in rows if r["failure"]}
    problems = []
    if ids != fail_ids:
        problems.append(f"실패 문항과 불일치: 빠짐 {sorted(set(fail_ids) - set(ids))} · 남음 {sorted(set(ids) - set(fail_ids))}")
    if len(ids) != len(set(ids)):
        problems.append("중복 문항")
    bad = [c["id"] for c in cases if c.get("cause") not in CAUSES]
    if bad:
        problems.append(f"원인 값 오류 {bad}")
    stale = [c["id"] for c in cases if c["id"] in auto and c.get("auto") != auto[c["id"]]]
    if stale:
        problems.append(f"auto 열이 현재 자동 판정과 다름 {stale}")
    dist = {c: sum(1 for x in cases if x.get("cause") == c) for c in CAUSES}
    return {"distribution": dist, "total": sum(dist.values()), "failures": len(fail_ids),
            "changed": [c["id"] for c in cases if c["id"] in auto and c.get("cause") != auto[c["id"]]],
            "ok": not problems, "problems": problems}


def recompute(args) -> int:
    """저장된 results.jsonl 로 지표·실패·원인만 다시 계산한다(API·심사 재호출 없음). 원본은 *_initial 로 보존."""
    out_dir = Path(args.recompute)
    items = {it["id"]: it for it in load_set(Path(args.set))}
    res_path, met_path = out_dir / "results.jsonl", out_dir / "metrics.json"
    raw = res_path.read_text(encoding="utf-8")
    if not (out_dir / "results_initial.jsonl").exists():
        (out_dir / "results_initial.jsonl").write_text(raw, encoding="utf-8", newline="\n")
        if met_path.exists():
            (out_dir / "metrics_initial.json").write_text(met_path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    rows = [json.loads(l) for l in raw.splitlines() if l.strip()]
    eq = equivalents()
    SEEDS.update(seed_ids())
    if args.trace:
        rids = {r["id"]: (r.get("done") or {}).get("request_id") for r in rows}
        summ = trace_summary(Path(args.trace), rids)
        (out_dir / "trace_summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for row in rows:
        it = items[row["id"]]
        if args.trace:
            row["trace_evidence_max"] = (summ.get(row["id"]) or {}).get("evidence_max")
        row["expected_refs"] = it["expected_refs"]
        score_row(it, row, eq)
    res_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    old = json.loads((out_dir / "metrics_initial.json").read_text(encoding="utf-8")) if (out_dir / "metrics_initial.json").exists() else {}
    args.base_url = old.get("base_url", args.base_url)
    args.retrieval_url = args.retrieval_url or ("recorded" if any(r.get("retrieval_ids_top5") is not None for r in rows) else None)
    metrics = summarize(rows, list(items.values()), args, out_dir.name, old.get("judge", {}).get("key_present", False))
    final_path = out_dir / "cause_final.json"
    if final_path.exists():
        metrics["cause_final"] = check_cause_final(json.loads(final_path.read_text(encoding="utf-8")), rows)
    metrics["recomputed"] = ("저장 결과로 재계산(API·심사 재호출 없음): recall_at5_retrieval 은 색인 대상 기대 근거(POL·FAQ·BG·P)만, "
                             "원인 추정은 시드 존재 여부·에이전트 트레이스(search_stage evidence, done.request_id 정확 일치) 기준, "
                             "Recall 은 엄격(문서 ID 일치)과 동치(정책↔FAQ, faqs.related_policy_ids) 둘 다" + (f" · trace={Path(args.trace).name}" if args.trace else ""))
    met_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(metrics["overall"], ensure_ascii=False))
    return 0


def block(rows: list[dict]) -> dict:
    col = [r for r in rows if r["status"] == "수집"]
    return {
        "n": len(rows), "collected": len(col), "collect_failed": len(rows) - len(col),
        "correctness": mean(r["judge_correctness"]["norm"] for r in col),
        "groundedness": mean(r["judge_groundedness"]["norm"] for r in col),
        "recall_at5": mean(r["recall_at5"] for r in col),
        "recall_at5_equiv": mean(r.get("recall_at5_equiv") for r in col),
        "recall_at5_retrieval": mean(r["recall_at5_retrieval"] for r in rows),
        "recall_at5_retrieval_equiv": mean(r.get("recall_at5_retrieval_equiv") for r in rows),
        "n_recall": sum(1 for r in col if r["recall_at5"] is not None),
        "n_recall_retrieval": sum(1 for r in rows if r["recall_at5_retrieval"] is not None),
        "pass_rate_correctness": mean((1.0 if r["judge_correctness"]["score"] >= PASS_SCORE else 0.0)
                                      for r in col if r["judge_correctness"]["score"] is not None),
        "factual_answers": sum(1 for r in col if r.get("factual")),
        "invalid_citation_count": sum(len(r.get("invalid_citations") or []) for r in col),
        "citation_rate_factual": mean((1.0 if r["citations"] else 0.0) for r in col if r.get("factual")),
        "prompt_tokens_mean": mean(((r.get("done") or {}).get("usage") or {}).get("prompt_tokens") for r in col),
        "prompt_tokens_max": max((t for t in (((r.get("done") or {}).get("usage") or {}).get("prompt_tokens") for r in col) if t is not None), default=None),
        "tool_match": mean(r["tool_match"] for r in col),
        "ttft_p50_ms": percentile([r["ttft_ms"] for r in col], 50),
        "ttft_p95_ms": percentile([r["ttft_ms"] for r in col], 95),
        "n_ttft": sum(1 for r in col if r["ttft_ms"] is not None),
        "judged": sum(1 for r in col if r["judge_correctness"]["score"] is not None),
        "failures": sum(1 for r in rows if r["failure"]),
    }


def summarize(rows, items, args, run_ts, has_key) -> dict:
    fails = sorted((r for r in rows if r["failure"]), key=severity)
    dist = {c: sum(1 for r in fails if r["cause"] == c) for c in CAUSES}
    return {
        "run_ts": run_ts, "base_url": args.base_url, "set": str(args.set), "n_items": len(items),
        "judge": {"enabled": not args.no_judge, "url": args.judge_url, "model_alias": args.judge_model, "key_present": has_key,
                  "pass_score": PASS_SCORE, "note": "생성·심사 모두 chat-large 별칭 → 자기 선호 편향 가능"},
        "recall_basis": "citation 이벤트 순서 상위 5" + (" + retrieval /search/hybrid top_k=5" if args.retrieval_url else ""),
        "overall": block(rows),
        "by_scenario": {s: block([r for r in rows if r["scenario"] == s]) for s in ("S1", "S2", "S3", "S4")},
        "failure_cases": [{"id": r["id"], "cause": r["cause"], "severity": round(severity(r), 4), "trace_evidence_max": r.get("trace_evidence_max"),
                           "correctness": r["judge_correctness"]["score"], "groundedness": r["judge_groundedness"]["score"],
                           "recall_at5": r["recall_at5"], "tool_match": r["tool_match"]} for r in fails],
        "cause_distribution": dist,
        "cause_total": sum(dist.values()),
        "collect_failed_ids": [r["id"] for r in rows if r["status"] != "수집"],
    }


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--base-url", default="http://localhost:8080")
    p.add_argument("--set", default=str(here / "quick_set.jsonl"))
    p.add_argument("--out-root", default=str(here.parent.parent / "P1_기획" / "quick-eval"))
    p.add_argument("--run-ts", default=None, help="YYMMDDhhmm — 없으면 시작 시각")
    p.add_argument("--judge-url", default="http://localhost:4000", help="AI Gateway(LiteLLM) — kubectl -n ai port-forward svc/ai-gateway 4000:4000")
    p.add_argument("--judge-model", default="chat-large")
    p.add_argument("--judge-key-env", default="LITELLM_MASTER_KEY", help="키를 읽을 환경 변수 이름(값은 출력하지 않음)")
    p.add_argument("--judge-timeout", type=float, default=120)
    p.add_argument("--no-judge", action="store_true")
    p.add_argument("--retrieval-url", default=None, help="선택: retrieval-service 직접 호출(검색 Recall@5)")
    p.add_argument("--timeout", type=float, default=180)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--recompute", default=None, help="RUN_TS 폴더 — 저장된 결과로 지표만 재계산")
    p.add_argument("--trace", default=None, help="재계산 시 agent-orchestrator 로그(JSON 줄) — done.request_id 와 정확히 일치하는 줄만 써서 trace_summary.json·원인 추정에 사용")
    args = p.parse_args(argv)
    return recompute(args) if args.recompute else run(args)


if __name__ == "__main__":
    sys.exit(main())
