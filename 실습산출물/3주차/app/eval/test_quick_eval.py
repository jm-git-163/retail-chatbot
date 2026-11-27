"""quick_eval.py 자기 시험 — 가짜 SSE 채팅 서버·가짜 심사(OpenAI 호환) 서버로 수집·지표·재시도·원인 분류를 검증한다.
실행: python -m pytest app/eval/test_quick_eval.py -q   (또는 python app/eval/test_quick_eval.py)
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quick_eval as qe  # noqa: E402

CALLS: dict[str, int] = {}


def sse(events: list[tuple[str, dict]]) -> bytes:
    out = [": ping\n\n"]
    for i, (name, data) in enumerate(events):
        out.append(f"id: {i}\nevent: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n")
    return "".join(out).encode("utf-8")


SCRIPTS = {
    # 정상 S3: 근거 2개, 기대 근거 모두 포함
    "Q-OK": [("agent", {"node": "router", "status": "end", "intent": "S3"}), ("agent", {"node": "faq_agent", "status": "start"}),
             ("token", {"seq": 1, "text": "배송비 없음."}), ("token", {"seq": 0, "text": "7일 이내 매장 반품 가능. "}),
             ("citation", {"id": "POL-OMNI#제1조", "kind": "policy", "title": "매장 반품", "snippet": "7일 이내"}),
             ("citation", {"id": "FAQ-01", "kind": "faq", "title": "FAQ"}),
             ("done", {"intent": "S3", "citations": ["POL-OMNI#제1조", "FAQ-01"], "needs_check": False, "request_id": "r"})],
    # 라우팅 오류: S2 기대인데 S1 로 감
    "Q-ROUTE": [("agent", {"node": "router", "status": "end", "intent": "S1"}), ("agent", {"node": "product_agent", "status": "start"}),
                ("token", {"seq": 0, "text": "셔츠 추천"}), ("done", {"intent": "S1", "citations": [], "needs_check": False, "request_id": "r"})],
    # reset 처리: 첫 토큰 버리고 새 토큰. 그래프 근거
    "Q-RESET": [("agent", {"node": "promo_agent", "status": "start"}), ("token", {"seq": 0, "text": "틀린 문장"}),
                ("reset", {"reason": "critic"}), ("token", {"seq": 0, "text": "10% 할인"}),
                ("citation", {"id": "G:P-1023>PR-2026-11D", "kind": "graph", "title": "g", "path": ["P-1023", "PR-2026-11D"]}),
                ("done", {"intent": "S2", "citations": [], "needs_check": False, "request_id": "r"})],
    # S4 안 3개
    "Q-VAR": [("agent", {"node": "copywriter_agent", "status": "start"}), ("token", {"seq": 0, "text": "안1", "variant": 1}),
              ("token", {"seq": 0, "text": "안2", "variant": 2}), ("reset", {"reason": "x", "variant": 2}),
              ("token", {"seq": 1, "text": "안2b", "variant": 2}),
              ("done", {"intent": "S4", "citations": [], "needs_check": False, "request_id": "r"})],
}


class ChatH(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8"))
        if self.path == "/v1/chat/completions":                    # 가짜 심사
            prompt = body["messages"][-1]["content"]
            CALLS["judge"] = CALLS.get("judge", 0) + 1
            if self.headers.get("Authorization") != "Bearer test-key":
                self.send_response(401); self.end_headers(); return
            score = 2 if "셔츠 추천" in prompt else 5
            content = f"설명: ```{{\"score\": {score}, \"reason\": \"ok\"}}```"
            raw = json.dumps({"model": "chat-large", "choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(raw)
            return
        msg = body["message"]
        CALLS[msg] = CALLS.get(msg, 0) + 1
        if msg == "Q-FLAKY" and CALLS[msg] == 1:                     # 첫 시도 500 → 재시도 성공
            self.send_response(500); self.end_headers(); return
        if msg == "Q-SLOW":                                           # 토큰을 0.3초 뒤, done 을 다시 0.3초 뒤에 보냄
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            raw = sse([("agent", {"node": "faq_agent", "status": "start"}), ("token", {"seq": 0, "text": "a"}),
                       ("done", {"intent": "S3", "citations": [], "needs_check": False, "request_id": "r"})])
            frames = [f + b"\n\n" for f in raw.split(b"\n\n") if f]          # [ping, agent, token, done]
            self.wfile.write(b"".join(frames[:2])); self.wfile.flush(); time.sleep(0.3)
            self.wfile.write(frames[2]); self.wfile.flush(); time.sleep(0.3)
            self.wfile.write(b"".join(frames[3:])); self.wfile.flush()
            return
        if msg == "Q-DEAD":                                           # 항상 error 이벤트 → 실패
            data = sse([("error", {"code": "LLM_UNAVAILABLE", "message": "x", "retryable": True, "request_id": "r"})])
        else:
            data = sse(SCRIPTS.get(msg, SCRIPTS["Q-OK"]))
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers(); self.wfile.write(data)


def item(i, sc, msg, refs, ans=True):
    return {"id": i, "scenario": sc, "user_type": "customer", "message": msg, "expected_answer": "x", "expected_refs": refs,
            "expected_agent": qe.AGENT_FOR[sc], "expected_intent": sc, "answerable": ans}


def test_unit_helpers():
    assert qe.norm_doc("POL-OMNI#제1조") == {"POL-OMNI"}
    assert qe.norm_doc("P-1023~2") == {"P-1023"}
    assert qe.norm_doc("BG-TONE#forbidden") == {"BG-TONE"}
    assert qe.norm_doc("G:P-1023>PR-2026-11D") == {"P-1023", "PR-2026-11D"}
    assert qe.recall_at_k(["A", "B"], ["A", "X"]) == 0.5
    assert qe.recall_at_k([], ["A"]) is None
    assert qe.recall_at_k(["F"], ["a", "b", "c", "d", "e", "F"]) == 0.0           # 6위는 제외
    assert qe.percentile([10, 20, 30, 40, 50, 60, 70, 80, 90, 100], 95) == 100
    assert qe.percentile([float(i) for i in range(1, 21)], 95) == 19.0
    assert qe.percentile([None, None], 95) is None
    assert qe.indexable(["PR-2026-11D", "P-1023", "POL-COUPON", "FAQ-01", "BG-TONE"]) == ["P-1023", "POL-COUPON", "FAQ-01", "BG-TONE"]
    assert qe.recall_at_k(qe.indexable(["PR-2026-12"]), ["X"]) is None                # 색인 대상 근거가 없으면 제외
    # 원인 분류 규칙
    seeds = {"P-1023", "PR-2026-11D", "POL-OMNI"}
    it = item("X", "S2", "m", ["P-1023", "PR-2026-11D"])
    base = {"tool_match": 1, "recall_at5": 0.0, "recall_at5_retrieval": 0.0}
    assert qe.classify(it, {**base, "tool_match": 0}, seeds) == "라우팅 오류"
    assert qe.classify(item("X", "S2", "m", ["P-9999"]), base, seeds) == "데이터 부족"
    assert qe.classify(it, {**base, "trace_evidence_max": 0}, seeds) == "검색 실패"
    assert qe.classify(it, {**base, "trace_evidence_max": 5}, seeds) == "생성 오류"       # 근거는 모였는데 실패
    assert qe.classify(it, base, seeds) == "검색 실패"                                    # 트레이스 없음 → Recall 기준
    assert qe.classify(it, {**base, "recall_at5_retrieval": 1.0}, seeds) == "생성 오류"
    assert "P-1023" in qe.seed_ids() and "POL-OMNI" in qe.seed_ids() and "BG-TONE" in qe.seed_ids()
    with tempfile.TemporaryDirectory() as td:
        lp = Path(td) / "o.log"
        lp.write_text('\n'.join([json.dumps({"requestId": "qe-S1-02-1", "msg": "search_stage", "evidence": 0}),
                                 json.dumps({"requestId": "qe-S1-02-1", "msg": "search_stage", "evidence": 5}),
                                 json.dumps({"requestId": "qe-S2-01-1", "msg": "search_stage", "evidence": 0}),
                                 "not json", json.dumps({"requestId": "other", "msg": "search_stage", "evidence": 9})]), encoding="utf-8")
        assert qe.trace_evidence(lp, {"S1-02": "qe-S1-02-1", "S2-01": "qe-S2-01-1"}) == {"S1-02": 5, "S2-01": 0}
    with tempfile.TemporaryDirectory() as td:
        lp = Path(td) / "o.jsonl"
        L = lambda rid, **k: json.dumps({"requestId": rid, **k})
        lp.write_text("\n".join([
            L("qe-S1-02-1", msg="search_stage", evidence=0, tool_calls=1, outcome="ok", tool_errors='[{"tool": "get_categories", "code": "BAD_INPUT"}]'),
            L("qe-S1-02-1", msg="search_stage", evidence=5, tool_calls=2, outcome="ok"),
            L("qe-S1-02-1", msg="model_call", role="gen", alias="chat-large", outcome="ok"),
            L("qe-S1-02-1", msg="search_model_error", error="OpenAITimeoutError"),
            L("qe-S2-01-1", msg="search_stage", evidence=0),
            # 음성: 같은 문항(S2-01)의 다른 요청(스모크·재시도) — 섞이면 안 된다
            L("qe-S2-01-0", msg="search_stage", evidence=9),
            L("qe-S2-01-0", msg="model_call", role="router", alias="chat-small", outcome="ok"),
            "not json", L("other", msg="search_stage", evidence=9)]), encoding="utf-8")
        rids = {"S1-02": "qe-S1-02-1", "S2-01": "qe-S2-01-1", "S3-01": None}
        assert qe.trace_evidence(lp, rids) == {"S1-02": 5, "S2-01": 0}
        ts = qe.trace_summary(lp, rids)
        assert [x["evidence"] for x in ts["S2-01"]["search_stages"]] == [0] and ts["S2-01"]["model_calls"] == {}
        assert ts["S1-02"]["search_stages"][0]["errors"] == ["get_categories:BAD_INPUT"]
        assert ts["S1-02"]["model_calls"] == {"gen/chat-large/ok": 1} and ts["S1-02"]["search_model_errors"] == ["OpenAITimeoutError"]
        assert "S3-01" not in ts
    # 정책 ↔ FAQ 동치 Recall(시드 faqs.related_policy_ids)
    eq = qe.equivalents()
    assert "FAQ-03" in eq["POL-SHIP"] and "POL-SHIP" in eq["FAQ-03"]
    assert qe.recall_at_k(["POL-SHIP", "POL-SHIP-REMOTE"], ["FAQ-04", "FAQ-03"]) == 0.0           # 엄격
    assert qe.recall_at_k_equiv(["POL-SHIP", "POL-SHIP-REMOTE"], ["FAQ-04", "FAQ-03"], eq) == 1.0  # 동치
    assert qe.recall_at_k_equiv(["POL-SHIP"], ["FAQ-01"], eq) == 0.0                              # 음성: 무관한 FAQ
    assert qe.recall_at_k_equiv(["POL-SHIP"], ["a", "b", "c", "d", "e", "FAQ-03"], eq) == 0.0     # 6위는 제외
    # 기대 근거끼리 동치면 한 묶음(중복 계산 방지)
    assert len(qe.equiv_groups(["POL-DEFECT", "FAQ-08"], eq)) == 1                                # FAQ-08 ↔ POL-DEFECT
    assert len(qe.equiv_groups(["POL-SHIP", "POL-SHIP-REMOTE"], eq)) == 2                         # 서로 다른 사실
    assert qe.recall_at_k_equiv(["POL-SHIP", "POL-SHIP-REMOTE"], ["FAQ-03"], eq) == 0.5           # 한쪽 묶음만
    assert qe.recall_at_k_equiv(["PR-2026-11B", "POL-COUPON"], ["FAQ-11"], eq) == 0.5             # PR 은 동치 없음
    # 사실 답변 판정(NFR-08 분모)
    assert qe.is_factual({"answer": "7일 이내 가능"}) and not qe.is_factual({"answer": "확인할 수 없습니다. 상담원"})
    assert not qe.is_factual({"answer": "  "})
    assert not qe.is_factual({"answer": ".일부 내용은 확인이 필요해 안내하지 못했어요. 상담원 연결: 고객센터"})     # S2-04 형태
    assert qe.is_factual({"answer": "고객이 부담합니다.일부 내용은 확인이 필요해 안내하지 못했어요. 상담원 연결: x"})
    seeds = {"P-1023", "PR-2026-11D", "POL-OMNI"}
    assert qe.invalid_citations({"citations": [{"id": "POL-OMNI#제1조"}, {"id": "G:P-1023>PR-2026-11D"}]}, seeds) == []
    assert qe.invalid_citations({"citations": [{"id": "P-9999"}, {"id": "G:P-1023>PR-9999-99"}, {"id": ""}]}, seeds) == ["P-9999", "G:P-1023>PR-9999-99", ""]
    # 사람 검토 원인 파일 검사기 — 양성 1 + 음성 4
    rows = [{"id": "A", "failure": True, "cause": "생성 오류"}, {"id": "B", "failure": True, "cause": "검색 실패"}, {"id": "C", "failure": False, "cause": None}]
    good = {"cases": [{"id": "A", "auto": "생성 오류", "cause": "검색 실패"}, {"id": "B", "auto": "검색 실패", "cause": "검색 실패"}]}
    r = qe.check_cause_final(good, rows)
    assert r["ok"] and r["total"] == r["failures"] == 2 and r["changed"] == ["A"] and r["distribution"]["검색 실패"] == 2
    assert not qe.check_cause_final({"cases": good["cases"][:1]}, rows)["ok"]                                              # 빠짐
    assert not qe.check_cause_final({"cases": good["cases"] + [{"id": "C", "auto": None, "cause": "생성 오류"}]}, rows)["ok"]  # 남음
    assert not qe.check_cause_final({"cases": [dict(good["cases"][0], cause="기타"), good["cases"][1]]}, rows)["ok"]          # 원인 값
    assert not qe.check_cause_final({"cases": [dict(good["cases"][0], auto="라우팅 오류"), good["cases"][1]]}, rows)["ok"]    # auto 불일치


def test_end_to_end():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ChatH)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    items = [item("T1", "S3", "Q-OK", ["POL-OMNI", "FAQ-01"]), item("T2", "S2", "Q-ROUTE", ["PR-2026-11D"]),
             item("T3", "S2", "Q-RESET", ["PR-2026-11D", "P-1023"]), item("T4", "S4", "Q-VAR", []),
             item("T5", "S3", "Q-FLAKY", ["POL-OMNI"]), item("T6", "S3", "Q-DEAD", ["POL-OMNI"]),
             item("T7", "S3", "Q-SLOW", ["POL-OMNI"])]
    with tempfile.TemporaryDirectory() as td:
        sp = Path(td) / "set.jsonl"
        sp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items), encoding="utf-8")
        import os
        os.environ["QE_TEST_KEY"] = "test-key"
        rc = qe.main(["--base-url", url, "--judge-url", url, "--judge-key-env", "QE_TEST_KEY", "--set", str(sp),
                      "--out-root", td, "--run-ts", "0000000000", "--timeout", "10"])
        rows = {r["id"]: r for r in map(json.loads, (Path(td) / "0000000000" / "results.jsonl").read_text(encoding="utf-8").splitlines())}
        m = json.loads((Path(td) / "0000000000" / "metrics.json").read_text(encoding="utf-8"))
        assert "test-key" not in (Path(td) / "0000000000" / "results.jsonl").read_text(encoding="utf-8")
        assert "test-key" not in json.dumps(m)
        # 재계산 모드: API 재호출 없이 같은 지표가 나오고 원본이 *_initial 로 보존된다
        before = dict(CALLS)
        assert qe.main(["--recompute", str(Path(td) / "0000000000"), "--set", str(sp)]) == 0
        assert CALLS == before
        m2 = json.loads((Path(td) / "0000000000" / "metrics.json").read_text(encoding="utf-8"))
        assert (Path(td) / "0000000000" / "results_initial.jsonl").exists() and (Path(td) / "0000000000" / "metrics_initial.json").exists()
        assert m2["overall"] == m["overall"] and m2["cause_total"] == len(m2["failure_cases"]) and "recomputed" in m2
    srv.shutdown()
    assert 250 <= rows["T7"]["ttft_ms"] < rows["T7"]["total_ms"] and rows["T7"]["total_ms"] >= 500   # 첫 토큰 시각 = 토큰 도착 시각
    assert rc == 2                                                   # 1건 수집 실패 → 종료 코드 2
    assert rows["T1"]["answer"] == "7일 이내 매장 반품 가능. 배송비 없음."   # seq 정렬
    assert rows["T1"]["recall_at5"] == 1.0 and rows["T1"]["tool_match"] == 1 and rows["T1"]["ttft_ms"] is not None
    assert rows["T1"]["judge_correctness"]["score"] == 5 and rows["T1"]["judge_correctness"]["norm"] == 1.0
    assert rows["T2"]["tool_match"] == 0 and rows["T2"]["failure"] and rows["T2"]["cause"] == "라우팅 오류"
    assert rows["T2"]["judge_correctness"]["norm"] == 0.25
    assert rows["T3"]["answer"] == "10% 할인" and rows["T3"]["recall_at5"] == 1.0
    assert rows["T4"]["variants"] == {"1": "안1", "2": "안2b"} or rows["T4"]["variants"] == {1: "안1", 2: "안2b"}
    assert rows["T4"]["recall_at5"] is None
    assert rows["T5"]["status"] == "수집" and rows["T5"]["attempts"] == 2
    assert rows["T6"]["status"] == "실패" and rows["T6"]["attempts"] == 2 and len(rows["T6"]["errors"]) == 2
    o = m["overall"]
    assert o["n"] == 7 and o["collected"] == 6 and o["collect_failed"] == 1
    assert abs(o["tool_match"] - 5 / 6) < 1e-3 and o["failures"] == 1
    assert o["factual_answers"] == 6 and abs(o["citation_rate_factual"] - 3 / 6) < 1e-3              # 근거 있음: T1·T3·T5(재시도 후 Q-OK)
    assert abs(o["pass_rate_correctness"] - 5 / 6) < 1e-3 and o["n_ttft"] == 6
    assert m["cause_total"] == len(m["failure_cases"]) == 1
    assert m["collect_failed_ids"] == ["T6"]


if __name__ == "__main__":
    test_unit_helpers(); test_end_to_end(); print("OK")
