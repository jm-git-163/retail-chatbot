"""SSE 수신기 — 이벤트마다 도착 시각(요청 시작 기준 초)을 남긴다.

프레임: `id:` · `event:` · `data:`(공백 유무 둘 다) + 빈 줄, 주석 `: ping`. data 는 chat.yaml StreamEvent JSON.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx


@dataclass
class StreamResult:
    status: int
    headers: dict[str, str]
    events: list[dict] = field(default_factory=list)     # data JSON + "_t"(초) + "_event"(SSE event 이름)
    pings: list[float] = field(default_factory=list)     # 주석 줄 도착 시각
    total_s: float = 0.0
    body: object = None                                  # 200 이 아닐 때 JSON 본문(또는 문자열)
    timed_out: bool = False
    request_id: str = ""

    # ---- 조회 도우미
    def of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == kind]

    @property
    def terminal(self) -> dict | None:
        ends = [e for e in self.events if e.get("type") in ("done", "error")]
        return ends[-1] if ends else None

    @property
    def done(self) -> dict | None:
        d = self.of("done")
        return d[-1] if d else None

    @property
    def error(self) -> dict | None:
        d = self.of("error")
        return d[-1] if d else None

    def router_end(self) -> dict | None:
        for e in self.events:
            if e.get("type") == "agent" and e.get("node") == "router" and e.get("status") == "end":
                return e
        return None

    def text(self, variant: int | None = None) -> str:
        """reset 을 반영한 최종 token 문자열(variant 지정 시 그 안만)."""
        parts: list[tuple[int | None, str]] = []
        for e in self.events:
            if e.get("type") == "reset":
                v = e.get("variant")
                parts = [p for p in parts if v is not None and p[0] != v]
            elif e.get("type") == "token":
                parts.append((e.get("variant"), e.get("text", "")))
        return "".join(t for v, t in parts if variant is None or v == variant)

    def citations(self, kind: str | None = None) -> list[dict]:
        return [e for e in self.of("citation") if kind is None or e.get("kind") == kind]

    def first_t(self, kind: str | None = None) -> float | None:
        for e in self.events:
            if kind is None or e.get("type") == kind:
                return e["_t"]
        return None

    def summary(self) -> dict:
        """JUnit property 로 남길 요약(비밀 없음)."""
        t = self.terminal or {}
        return {"status": self.status, "events": len(self.events), "pings": len(self.pings),
                "total_s": round(self.total_s, 2), "terminal": t.get("type"), "code": t.get("code"),
                "intent": t.get("intent"), "citations": t.get("citations"), "needs_check": t.get("needs_check"),
                "first_event_s": None if not self.events else round(self.events[0]["_t"], 2),
                "first_token_s": None if self.first_t("token") is None else round(self.first_t("token"), 2),
                "request_id": self.request_id, "timed_out": self.timed_out}


def _parse_data(raw: str, event_name: str | None) -> dict:
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return {"type": event_name or "message", "_raw": raw}
    if not isinstance(obj, dict):
        return {"type": event_name or "message", "_raw": raw}
    obj.setdefault("type", event_name or "message")
    return obj


def stream_post(client: httpx.Client, url: str, body: dict, headers: dict | None = None,
                deadline_s: float = 95.0) -> StreamResult:
    """POST 후 스트림을 끝(done·error·연결 종료)까지 또는 deadline_s 까지 읽는다."""
    hdrs = {"Accept": "text/event-stream", "Content-Type": "application/json", **(headers or {})}
    t0 = time.perf_counter()
    timeout = httpx.Timeout(connect=5.0, read=deadline_s, write=10.0, pool=5.0)
    with client.stream("POST", url, json=body, headers=hdrs, timeout=timeout) as r:
        res = StreamResult(status=r.status_code, headers={k.lower(): v for k, v in r.headers.items()},
                           request_id=r.headers.get("x-request-id", ""))
        if r.status_code != 200 or "text/event-stream" not in r.headers.get("content-type", ""):
            raw = r.read().decode("utf-8", "replace")
            try:
                res.body = json.loads(raw)
            except json.JSONDecodeError:
                res.body = raw
            res.total_s = time.perf_counter() - t0
            return res
        ev_name: str | None = None
        data: list[str] = []
        try:
            for line in r.iter_lines():
                now = time.perf_counter() - t0
                if now > deadline_s:
                    res.timed_out = True
                    break
                if line == "":
                    if data:
                        ev = _parse_data("\n".join(data), ev_name)
                        ev["_t"] = now
                        ev["_event"] = ev_name
                        res.events.append(ev)
                    ev_name, data = None, []
                    continue
                if line.startswith(":"):
                    res.pings.append(now)
                    continue
                k, _, v = line.partition(":")
                v = v[1:] if v.startswith(" ") else v
                if k == "event":
                    ev_name = v
                elif k == "data":
                    data.append(v)
            else:
                if data:  # 마지막 빈 줄 없이 끝난 경우
                    ev = _parse_data("\n".join(data), ev_name)
                    ev["_t"] = time.perf_counter() - t0
                    ev["_event"] = ev_name
                    res.events.append(ev)
        except httpx.ReadTimeout:
            res.timed_out = True
        res.total_s = time.perf_counter() - t0
        return res


def check_order(events: list[dict]) -> list[str]:
    """P-5 순서 규칙 O-1~O-5 위반 목록(빈 목록 = 위반 0).

    O-1 agent 는 어디에나 · O-2 token.seq 는 0부터 1씩 증가(reset 뒤에는 지운 범위의 시작으로 되돌아갈 수 있음)
    O-3 reset 뒤에는 새 token · O-4 citation 은 마지막 token 뒤·done 앞 · O-5 done/error 정확히 1회로 끝.
    """
    v: list[str] = []
    expected = 0
    after_reset = False
    seen_citation = False
    terminals = [i for i, e in enumerate(events) if e.get("type") in ("done", "error")]
    if len(terminals) != 1:
        v.append(f"O-5 done/error {len(terminals)}회(정확히 1회여야 함)")
    elif terminals[0] != len(events) - 1:
        v.append(f"O-5 종료 이벤트 뒤에 이벤트 {len(events) - 1 - terminals[0]}개")
    for i, e in enumerate(events):
        t = e.get("type")
        if t == "token":
            seq = e.get("seq")
            if not isinstance(seq, int):
                v.append(f"O-2 #{i} seq 없음")
            elif after_reset and seq <= expected:
                expected = seq + 1
            elif seq != expected:
                v.append(f"O-2 #{i} seq={seq}, 기대 {expected}")
                expected = seq + 1
            else:
                expected += 1
            after_reset = False
            if seen_citation:
                v.append(f"O-4 #{i} citation 뒤에 token")
        elif t == "reset":
            after_reset = True
        elif t == "citation":
            seen_citation = True
        elif t in ("agent", "done", "error"):
            pass
        else:
            v.append(f"#{i} 알 수 없는 이벤트 type={t}")
    if after_reset:
        v.append("O-3 reset 뒤에 token 없이 끝남")
    return v


def record_stream(record_property, prefix: str, res: StreamResult) -> None:
    """스트림 요약을 JUnit property 로 남긴다(비밀 없음)."""
    for k, v in res.summary().items():
        record_property(f"{prefix}.{k}", v)
