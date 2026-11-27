"""툴 결과(ToolMessage) → 근거(Evidence)·사실(Fact) — 근거 ID 는 코드가 붙인다(설계서 G-4).

Evidence = {id, kind(product·promotion·policy·faq·brand_guide·graph), title, source, snippet, values, path?, card?}
status="error" ToolMessage(한도 미들웨어 차단·툴 오류)와 {"error": …} 내용은 근거로 바꾸지 않는다(설계서 §3.1 ①).
툴 결과의 텍스트(title·snippet 등)는 신뢰하지 않는 입력이다 — 여기서는 값만 옮기고, 생성 프롬프트가 <근거 n> 으로 감싼다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

SNIPPET_MAX = 300


@dataclass
class Collected:
    evidence: dict[str, dict] = field(default_factory=dict)
    facts: dict[str, dict] = field(default_factory=dict)
    hits: list[dict] = field(default_factory=list)          # search_hybrid 원본 hit(TBD-06 관련도 판정)
    degraded: bool = False
    products_totals: list[int] = field(default_factory=list)   # 조건 조회(get_products, ids 아님)의 total 순서
    ok_tools: int = 0
    errors: list[dict] = field(default_factory=list)
    blocked: int = 0

    def add_tool_message(self, msg: Any) -> None:
        name = getattr(msg, "name", None)
        if getattr(msg, "status", "success") == "error":
            self.blocked += 1                       # 한도 미들웨어 차단 메시지 등
            return
        try:
            data = json.loads(msg.content) if isinstance(msg.content, str) else msg.content
        except (TypeError, ValueError):
            self.errors.append({"tool": name, "code": "NOT_JSON"})
            return
        if not isinstance(data, dict):
            return
        if "error" in data:
            self.errors.append({"tool": name, "code": (data.get("error") or {}).get("code")})
            return
        self.ok_tools += 1
        handler = getattr(self, f"_from_{name}", None)
        if handler:
            handler(data, getattr(msg, "artifact", None))

    # -------------------------------------------------------------- 툴별 변환
    def _put(self, ev: dict, prefer_existing_values: bool = False) -> None:
        old = self.evidence.get(ev["id"])
        if old and prefer_existing_values and old.get("values"):
            return                                   # catalog 원본 수치를 검색 스니펫으로 덮지 않는다
        self.evidence[ev["id"]] = ev

    def _from_get_products(self, data: dict, _a: Any) -> None:
        if "missing_ids" not in data:                # 조건 조회(ids 조회는 missing_ids 를 채운다)
            self.products_totals.append(int(data.get("total", 0)))
        for p in data.get("items", []):
            values = {k: p[k] for k in ("price", "material", "colors", "category_id", "brand_id") if k in p}
            card = {"name": p["name"], "price": p["price"]}
            if p.get("material"):
                card["material"] = p["material"]
            if p.get("image_url"):
                card["image_url"] = p["image_url"]
            self._put({"id": p["id"], "kind": "product", "title": p["name"], "source": "catalog-service 상품",
                       "snippet": (p.get("description") or "")[:SNIPPET_MAX], "values": values, "card": card})

    def _from_get_promotions(self, data: dict, _a: Any) -> None:
        for p in data.get("items", []):
            values = {k: p.get(k) for k in ("discount_type", "discount_value", "starts_on", "ends_on", "channel",
                                            "stackable", "active", "conditions", "product_ids", "category_ids") if k in p}
            self._put({"id": p["id"], "kind": "promotion", "title": p["name"], "source": "catalog-service 프로모션",
                       "snippet": (p.get("conditions") or "")[:SNIPPET_MAX], "values": values})

    def _from_search_hybrid(self, data: dict, _a: Any) -> None:
        if data.get("degraded"):
            self.degraded = True
        for h in data.get("hits", []):
            self.hits.append(h)
            kind = h.get("doc_type") or "policy"
            eid = h.get("chunk_id") or h["doc_id"]
            self._put({"id": eid, "kind": kind, "title": h["title"], "source": h.get("source", ""),
                       "snippet": (h.get("snippet") or "")[:SNIPPET_MAX], "values": {},
                       "rank": {"bm25_rank": h.get("bm25_rank"), "vector_rank": h.get("vector_rank")}},
                      prefer_existing_values=True)

    def _from_search_graph(self, data: dict, _a: Any) -> None:
        for f in data.get("facts", []):
            fid = f"{f['subject']}|{f['relation']}|{f['object']}"
            self.facts[fid] = {"id": fid, **f}
            props = f.get("properties") or {}
            status = props.get("status")
            title = f"{f['subject']} {f['relation']} {f['object']}" + (f" ({status})" if status else "")
            self._put({"id": f"G:{f['subject']}>{f['object']}", "kind": "graph", "title": title,
                       "source": "retrieval-service 그래프", "snippet": " ".join(f.get("path", []))[:SNIPPET_MAX],
                       "values": {k: props[k] for k in ("status", "starts_on", "ends_on", "channel", "stackable") if k in props},
                       "path": list(f.get("path", []))})

    def _from_get_categories(self, data: dict, _a: Any) -> None:
        return                                       # 이름 → ID 변환용(근거 아님)


def tbd06_sufficient(hits: list[dict], rank_max: int) -> tuple[bool, bool]:
    """설계서 §11 TBD-06: doc_type ∈ {policy, faq} hit 중 bm25_rank ≤ k 이고 vector_rank ≤ k 인 것 ≥ 1.
    degraded(모든 hit vector_rank 가 null) 면 bm25_rank = 1 인 hit 이 있을 때만. 반환 (충분, BM25 단독 판정)."""
    hs = [h for h in hits if (h.get("doc_type") or "policy") in ("policy", "faq")]
    if hs and all(h.get("vector_rank") is None for h in hs):
        return any(h.get("bm25_rank") == 1 for h in hs), True
    return any(h.get("bm25_rank") is not None and h.get("vector_rank") is not None
               and h["bm25_rank"] <= rank_max and h["vector_rank"] <= rank_max for h in hs), False
