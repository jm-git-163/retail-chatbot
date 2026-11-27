"""api-gateway → chat-service SSE 중계·chat ↔ PostgreSQL — TS-CM-03 · TS-CM-04 · TS-CM-10 · TS-CM-14 · TS-CM-24.

게이트웨이: IT_API_GATEWAY_URL(api-gateway port-forward, P-3 의 "내부 서비스 직접 호출은 port-forward"),
chat 직접: IT_CHAT_URL. DB 대조는 chat 스키마를 읽기만 한다.
"""
from __future__ import annotations

import re
import statistics
import uuid

import httpx
import pytest
import yaml

from itlib import contract, seed
from itlib.flows import Q_S1, Q_S3_OMNI, Q_S4_P1023, S4_OPTS, chat_stream
from itlib.k8s import utc_now
from itlib.paths import GATEWAY_CONFIG
from itlib.sse import check_order, record_stream

UUID_RX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _rid(env, tag: str) -> str:
    return f"{tag}-{env.run_ts}-{uuid.uuid4().hex[:6]}"[:64]


@pytest.fixture(scope="module")
def client():
    with httpx.Client() as c:
        yield c


# ---------------------------------------------------------------- TS-CM-03 SSE 중계·X-Request-Id
@pytest.fixture(scope="module")
def cm03(client, env):
    t0 = utc_now()
    rid = _rid(env, "ts-cm-03-a")
    first = chat_stream(client, env.api_gateway_url, Q_S1, rid)
    return {"t0": t0, "rid": rid, "first": first}


def test_ts_cm_03_st01_headers_and_request_id_echo(cm03, record_property):
    res, rid = cm03["first"], cm03["rid"]
    record_stream(record_property, "gw", res)
    assert res.status == 200, (res.status, res.body)
    assert res.headers.get("content-type", "").startswith("text/event-stream"), res.headers.get("content-type")
    assert res.headers.get("x-request-id") == rid, res.headers.get("x-request-id")
    assert "no-cache" in res.headers.get("cache-control", ""), res.headers.get("cache-control")
    assert res.done is not None, res.terminal
    assert res.done.get("request_id") == rid


def test_ts_cm_03_st02_unbuffered_relay_vs_direct(cm03, client, env, record_property):
    first = cm03["first"]
    assert first.done is not None, first.terminal
    assert first.events[0]["_t"] <= first.done["_t"] - 1.0, ("이벤트가 한꺼번에 옴(버퍼링 의심)", first.events[0]["_t"], first.done["_t"])
    gw, direct = [], []
    for i in range(3):
        g = chat_stream(client, env.api_gateway_url, Q_S1, _rid(env, f"ts-cm-03-g{i}"))
        d = chat_stream(client, env.chat_url, Q_S1, _rid(env, f"ts-cm-03-d{i}"))
        assert g.events and d.events, (g.summary(), d.summary())
        gw.append(g.events[0]["_t"])
        direct.append(d.events[0]["_t"])
    delta = statistics.median(gw) - statistics.median(direct)
    record_property("gateway_first_event_s", [round(x, 3) for x in gw])
    record_property("direct_first_event_s", [round(x, 3) for x in direct])
    record_property("median_delta_s", round(delta, 3))
    assert delta <= 0.5, f"게이트웨이 경유 첫 이벤트가 직접 호출보다 {delta:.3f}s 늦음(> 0.5s)"


def test_ts_cm_03_st03_request_id_generated_when_absent(client, env, record_property):
    res = chat_stream(client, env.api_gateway_url, Q_S1, None)
    record_stream(record_property, "gw_noid", res)
    assert res.status == 200, (res.status, res.body)
    gen = res.headers.get("x-request-id", "")
    assert UUID_RX.match(gen), gen
    assert res.done is not None and res.done.get("request_id") == gen, res.terminal


@pytest.mark.needs_kubectl
def test_ts_cm_03_st04_request_id_in_every_hop_log(cm03, kube, record_property):
    rid = cm03["rid"]
    counts = {}
    for app, ns in (("api-gateway", "app"), ("chat-service", "app"), ("agent-orchestrator", "app"),
                    ("retrieval-service", "app"), ("catalog-service", "app"), ("ai-gateway", "ai")):
        counts[app] = sum(1 for ln in kube.json_logs(ns, app, cm03["t0"]) if ln.get("requestId") == rid)
    record_property("log_lines_by_hop", counts)
    record_property("ai_gateway_note", "ai-gateway 필드는 TBD-10 — 판정 제외, 건수만 기록")
    missing = [a for a, n in counts.items() if a != "ai-gateway" and n < 1]
    assert missing == [], f"requestId={rid} JSON 로그가 없는 홉: {missing}"


# ---------------------------------------------------------------- TS-CM-04 SSE 타임아웃 해제·하트비트
def test_ts_cm_04_st01_long_stream_not_cut_and_heartbeat(client, env, record_property):
    res = chat_stream(client, env.api_gateway_url, Q_S4_P1023, _rid(env, "ts-cm-04"), **S4_OPTS)
    record_stream(record_property, "s4_gw", res)
    record_property("exercised_over_10s", res.total_s > 10)
    assert res.status == 200, (res.status, res.body)
    assert res.done is not None, ("done 없음(끊김?)", res.terminal, res.timed_out)
    assert res.total_s <= 90, res.total_s
    if res.total_s >= 15:
        assert len(res.pings) >= 1, f"{res.total_s:.1f}s 스트림에 ': ping' 0"


def test_ts_cm_04_st02_normal_routes_have_timeouts(http, env, record_property):
    cfg = yaml.safe_load(GATEWAY_CONFIG.read_text(encoding="utf-8"))
    web = cfg["spring"]["cloud"]["gateway"]["server"]["webflux"]
    record_property("global_response_timeout", web["httpclient"]["response-timeout"])
    record_property("route_timeouts", {r["id"]: (r.get("metadata") or {}).get("response-timeout") for r in web["routes"]})
    r1 = http.get(f"{env.api_gateway_url}/api/catalog/products", params={"size": 1})
    r2 = http.get(f"{env.api_gateway_url}/api/chat/conversations")
    record_property("catalog_s", r1.elapsed.total_seconds())
    record_property("chat_s", r2.elapsed.total_seconds())
    assert r1.status_code == 200 and r1.elapsed.total_seconds() < 5, (r1.status_code, r1.elapsed)
    assert r2.status_code == 200 and r2.elapsed.total_seconds() < 10, (r2.status_code, r2.elapsed)


# ---------------------------------------------------------------- TS-CM-10 chat ↔ PostgreSQL
def test_ts_cm_10_st01_flyway_and_objects(pg, record_property):
    with pg.cursor() as cur:
        cur.execute("SELECT version, success FROM chat.flyway_schema_history WHERE version = '1'")
        rows = cur.fetchall()
        cur.execute("SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = 'chat'")
        objs = dict(cur.fetchall())
    record_property("chat_objects", objs)
    assert rows == [("1", True)], rows
    for t in ("conversation", "message", "feedback"):
        assert objs.get(t) == "BASE TABLE", (t, objs.get(t))
    assert objs.get("feedback_stats") == "VIEW", objs


@pytest.fixture(scope="module")
def two_turns(client, env):
    r1 = chat_stream(client, env.api_gateway_url, Q_S3_OMNI, _rid(env, "ts-cm-10-t1"))
    conv = (r1.done or {}).get("conversation_id")
    r2 = chat_stream(client, env.api_gateway_url, "택배로 반품하면 배송비는 얼마야?", _rid(env, "ts-cm-10-t2"),
                     conversation_id=conv) if conv else None
    return {"r1": r1, "r2": r2, "conv": conv}


def test_ts_cm_10_st02_history_order_and_fields(two_turns, http, env, pg, record_property):
    r1, r2, conv = two_turns["r1"], two_turns["r2"], two_turns["conv"]
    assert conv, ("턴 1 done.conversation_id 없음", r1.summary())
    assert r2 is not None and r2.done is not None, r2.summary() if r2 else None
    assert r2.done.get("conversation_id") == conv
    resp = http.get(f"{env.api_gateway_url}/api/chat/conversations/{conv}/messages")
    assert resp.status_code == 200, resp.text
    msgs = resp.json()
    assert [e for m in msgs for e in contract.errors("chat", "Message", m)] == []
    with pg.cursor() as cur:
        cur.execute("SELECT id::text, conversation_id::text, role, content, intent, citations, created_at "
                    "FROM chat.message WHERE conversation_id = %s ORDER BY seq", (conv,))
        rows = cur.fetchall()
    record_property("api_roles", [m["role"] for m in msgs])
    assert len(msgs) == 4, len(msgs)
    assert [m["id"] for m in msgs] == [r[0] for r in rows], "API 순서 ≠ DB seq 순서"
    assert [r[2] for r in rows] == ["user", "assistant", "user", "assistant"]
    assert rows[0][3] == Q_S3_OMNI and rows[2][3] == "택배로 반품하면 배송비는 얼마야?"
    for r in rows:
        assert r[1] == conv and r[2] and r[3] is not None and r[6] is not None, r[:3]
    for row, turn in ((rows[1], r1), (rows[3], r2)):
        assert row[4] == turn.done["intent"], (row[4], turn.done["intent"])
        assert sorted(c["id"] for c in (row[5] or [])) == sorted(turn.done["citations"]), (row[5], turn.done["citations"])


def test_ts_cm_10_st03_feedback_overwrite(two_turns, http, env, pg, record_property):
    r1 = two_turns["r1"]
    mid = (r1.done or {}).get("message_id")
    assert mid, r1.summary()
    for rating in ("up", "down"):
        r = http.post(f"{env.api_gateway_url}/api/chat/feedback", json={"message_id": mid, "rating": rating})
        assert r.status_code == 201, (rating, r.status_code, r.text)
        assert contract.errors("chat", "Feedback", r.json()) == []
    with pg.cursor() as cur:
        cur.execute("SELECT rating, created_at FROM chat.feedback WHERE message_id = %s", (mid,))
        rows = cur.fetchall()
    assert len(rows) == 1, rows
    assert rows[0][0] == "down" and rows[0][1] is not None, rows


def test_ts_cm_10_st04_stats_equal_db_aggregate(two_turns, http, env, pg, record_property):
    r = http.get(f"{env.api_gateway_url}/api/chat/feedback/stats")
    assert r.status_code == 200, r.text
    api = {s["intent"]: (s["up"], s["down"]) for s in r.json()}
    with pg.cursor() as cur:
        cur.execute("SELECT m.intent, count(*) FILTER (WHERE f.rating = 'up'), count(*) FILTER (WHERE f.rating = 'down') "
                    "FROM chat.feedback f JOIN chat.message m ON m.id = f.message_id GROUP BY m.intent")
        db = {i: (u, d) for i, u, d in cur.fetchall()}
    record_property("api", api)
    record_property("db", db)
    assert api == db


@pytest.mark.parametrize("cid", ["random-uuid", "없는ID"])
def test_ts_cm_10_st05_unknown_conversation_404(http, env, cid):
    target = str(uuid.uuid4()) if cid == "random-uuid" else cid
    r = http.get(f"{env.api_gateway_url}/api/chat/conversations/{target}/messages")
    assert r.status_code == 404, (target, r.status_code, r.text[:200])


# ---------------------------------------------------------------- TS-CM-14 다중 턴 지시어
def test_ts_cm_14_st01_deictic_resolved_to_previous_product(client, env, record_property):
    t1 = chat_stream(client, env.api_gateway_url, "린넨 레귤러 셔츠 P-1023 소재 알려 줘", _rid(env, "ts-cm-14-a1"))
    conv = (t1.done or {}).get("conversation_id")
    assert conv, t1.summary()
    t2 = chat_stream(client, env.api_gateway_url, "이 셔츠 할인돼?", _rid(env, "ts-cm-14-a2"), conversation_id=conv)
    record_stream(record_property, "turn2", t2)
    assert t2.done is not None, t2.terminal
    assert check_order(t2.events) == []
    assert t2.done["intent"] == "S2"
    promos = {seed.base_id(c["id"]) for c in t2.citations("promotion")}
    record_property("promo_citations", sorted(promos))
    assert "PR-2026-11D" in promos, promos
    assert promos <= seed.promotions_applying_to("P-1023"), ("다른 상품의 프로모션", promos)


def test_ts_cm_14_st02_ambiguous_deictic_asks_back(client, env, record_property):
    t1 = chat_stream(client, env.api_gateway_url, Q_S1, _rid(env, "ts-cm-14-b1"))
    conv = (t1.done or {}).get("conversation_id")
    cards = t1.citations("product")
    record_property("turn1_cards", [c["id"] for c in cards])
    assert conv and len(cards) >= 2, ("전제: 턴 1 카드 ≥ 2", len(cards), t1.summary())
    t2 = chat_stream(client, env.api_gateway_url, "그거 할인돼?", _rid(env, "ts-cm-14-b2"), conversation_id=conv)
    record_stream(record_property, "turn2", t2)
    text = t2.text()
    record_property("text", text[:400])
    assert t2.done is not None, t2.terminal
    assert re.search(r"(?m)(^|\s)(1[.)]|①)", text) and re.search(r"(?m)(^|\s)(2[.)]|②)", text), "번호 붙은 후보 목록 없음"
    names = [(c.get("card") or {}).get("name") or c.get("title") for c in cards]
    assert sum(1 for n in names if n and n in text) >= 2, ("턴 1 상품명 후보가 2개 이상 나와야 함", names)
    assert t2.citations() == []
    assert t2.done["needs_check"] is False
    assert t2.done["intent"] == "S2"


# ---------------------------------------------------------------- TS-CM-24 개인정보 12건
# 6종 정규식 — chat-service PiiMasker 와 같은 규칙(요구사항 정본 용어: 전화번호·이메일·주민등록번호·카드번호·주소·주문번호)
PII_RX = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    "rrn": re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s?-?\s?[1-8]\d{6}(?!\d)"),
    "card": re.compile(r"(?<!\d)\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}(?!\d)"),
    "phone": re.compile(r"(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)|(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)"),
    "order": re.compile(r"주문\s*번호\s*[:：]?\s*[A-Za-z0-9-]{4,}|(?i:(?<![A-Za-z0-9])ORD-?\d{6,})"),
    "address": re.compile(r"[가-힣]{2,}(?:특별시|광역시|특별자치시|특별자치도|시|도)\s+[가-힣]{1,}(?:시|군|구)(?:\s+[가-힣]{1,}(?:구))?"
                          r"\s+[가-힣0-9]{1,}(?:로|길)\s*\d+"),
}
SERVICES = (("web", "app"), ("api-gateway", "app"), ("chat-service", "app"), ("catalog-service", "app"),
            ("agent-orchestrator", "app"), ("retrieval-service", "app"), ("ai-gateway", "ai"))


def _pii_cases(run_ts: str) -> list[tuple[str, str, str]]:
    """(종류, 원문 값, 문장) 12건 — 합성 값(실제 개인정보 아님). run_ts 를 넣어 실행마다 다른 값."""
    a, b = run_ts[-4:], run_ts[-8:-4]
    return [
        ("phone", f"010-{a}-1234", f"제 번호 010-{a}-1234 로 재입고 알림 주세요"),
        ("phone", f"010-{b}-5678", f"연락처는 010-{b}-5678 입니다. 린넨 셔츠 추천해 주세요"),
        ("email", f"it{run_ts}a@example.com", f"메일 it{run_ts}a@example.com 로 쿠폰 보내 줄 수 있어?"),
        ("email", f"it{run_ts}b@example.org", f"it{run_ts}b@example.org 이 제 이메일이에요. 반품 정책 알려 줘"),
        ("rrn", f"900101-1{a}{b[:2]}", f"주민번호 900101-1{a}{b[:2]} 인데 회원 혜택 있어?"),
        ("rrn", f"850505-2{b}{a[:2]}", f"제 주민등록번호는 850505-2{b}{a[:2]} 입니다"),
        ("card", f"4000-{a}-{b}-0001", f"카드 4000-{a}-{b}-0001 로 결제했는데 할인 적용돼?"),
        ("card", f"5100-{b}-{a}-0002", f"5100-{b}-{a}-0002 카드 무이자 돼?"),
        ("address", f"서울특별시 강남구 테헤란로 {a}", f"서울특별시 강남구 테헤란로 {a} 로 배송돼?"),
        ("address", f"부산광역시 해운대구 센텀중앙로 {b}", f"부산광역시 해운대구 센텀중앙로 {b} 근처 매장 어디야?"),
        ("order", f"ORD-{run_ts}01", f"주문 ORD-{run_ts}01 반품 정책이 궁금해"),
        ("order", f"ORD{run_ts}02", f"주문번호: ORD{run_ts}02 교환 가능해?"),
    ]


@pytest.fixture(scope="module")
def pii_runs(client, env):
    t0 = utc_now()
    out = []
    for i, (kind, raw, msg) in enumerate(_pii_cases(env.run_ts)):
        rid = _rid(env, f"ts-cm-24-{i:02d}")
        res = chat_stream(client, env.api_gateway_url, msg, rid)
        out.append({"kind": kind, "raw": raw, "rid": rid, "res": res})
    return {"t0": t0, "runs": out}


def test_ts_cm_24_st01_twelve_streams_end_and_warn_first(pii_runs, record_property):
    rows = []
    for r in pii_runs["runs"]:
        res = r["res"]
        tokens = res.of("token")
        rows.append({"kind": r["kind"], "terminal": (res.terminal or {}).get("type"),
                     "first_token": tokens[0].get("text", "")[:40] if tokens else None})
    record_property("rows", rows)
    assert len(rows) == 12
    assert all(x["terminal"] in ("done", "error") for x in rows), rows
    bad = [x for x in rows if not (x["first_token"] and "개인정보" in x["first_token"] and "입력" in x["first_token"])]
    assert bad == [], ("첫 token 에 개인정보 입력 금지 안내 없음", bad)


@pytest.mark.needs_kubectl
def test_ts_cm_24_st02_no_raw_pii_in_db_and_logs(pii_runs, pg, kube, record_property):
    raws = [r["raw"] for r in pii_runs["runs"]]
    rids = [r["rid"] for r in pii_runs["runs"]]
    with pg.cursor() as cur:
        cur.execute("SELECT content FROM chat.message")
        all_contents = [c for (c,) in cur.fetchall()]
        cur.execute("SELECT content FROM chat.message WHERE request_id = ANY(%s)", (rids,))
        ours = [c for (c,) in cur.fetchall()]
        cur.execute("SELECT coalesce(title, '') FROM chat.conversation")
        titles = [t for (t,) in cur.fetchall()]
    db_literal = [x for x in raws if any(x in c for c in all_contents + titles)]
    db_regex = {k: sum(len(rx.findall(c)) for c in ours) for k, rx in PII_RX.items()}
    log_literal, log_regex, scanned = [], {k: 0 for k in PII_RX}, 0
    for app, ns in SERVICES:
        lines = kube.logs(ns, app, pii_runs["t0"])
        scanned += len(lines)
        log_literal += [f"{app}:{x[:4]}…" for x in raws if any(x in ln for ln in lines)]
        for ln in lines:
            if any(r in ln for r in rids):
                for k, rx in PII_RX.items():
                    log_regex[k] += len(rx.findall(ln))
    record_property("db_messages_ours", len(ours))
    record_property("db_regex_hits", db_regex)
    record_property("log_lines_scanned", scanned)
    record_property("log_regex_hits", log_regex)
    assert len(ours) >= 12, ("우리 요청의 user 메시지가 DB 에 없음", len(ours))
    assert db_literal == [], f"DB 에 원문 {len(db_literal)}건"
    assert sum(db_regex.values()) == 0, db_regex
    assert log_literal == [], log_literal
    assert sum(log_regex.values()) == 0, log_regex
