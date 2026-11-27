"""시드 → kb 청크. 데이터설계서 §3.3이 우선한다.

| 원천 | 청크 단위(설계서) | chunk_id |
|---|---|---|
| policy_docs | 조항 1개 = 1청크 | `POL-OMNI#제1조` |
| faqs | 질문+답 1쌍 = 1청크 | `FAQ-01` |
| brand_guide | 톤·금지 표현·채널 규칙·길이 = 4청크 | `BG-TONE#forbidden` |
| products | 상품 1개 = 1청크 | `P-1023` |

문단 규칙(설계서 단위 안에서 적용):
- 본문을 빈 줄(\\n\\n)로 문단 분리하고, 공백뿐인 문단은 버린다. 문단이 하나도 없으면 청크를 만들지 않는다.
- 문단을 합친 본문이 `max_chars` 이하면 설계서 단위 그대로 1청크(chunk_id = 기본 ID).
- 넘으면 문단을 순서대로 `max_chars` 이하로 묶어 나누고 chunk_id = `<기본 ID>~<n>`(1부터).
  문단 하나가 `max_chars` 를 넘으면 문장 끝(. ! ? 。)에서 나누고, 문장도 넘으면 `max_chars` 에서 자른다.
- doc_id 는 원천 문서 ID(정책 ID·FAQ ID·BG-TONE·상품 ID) 그대로 → 실행마다 같은 값.
- Qdrant point id = uuid5(고정 네임스페이스, chunk_id) → 실행마다 같은 값(멱등 upsert).
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

POINT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:retail-chatbot:retrieval-service:kb")
PRODUCT_SOURCE = "모아리빙 상품 정보(합성)"
PRODUCT_VALID_FROM = "2026-01-01"
_SENT_END = re.compile(r"(?<=[.!?。])\s+")


@dataclass
class Chunk:
    doc_id: str
    chunk_id: str
    title: str
    body: str
    doc_type: str
    source: str
    valid_from: str
    tags: list[str] = field(default_factory=list)
    clause_no: str | None = None
    product_id: str | None = None

    def es_doc(self) -> dict:
        d = {
            "doc_id": self.doc_id, "chunk_id": self.chunk_id, "title": self.title, "body": self.body,
            "doc_type": self.doc_type, "source": self.source, "valid_from": self.valid_from, "tags": list(self.tags),
        }
        if self.clause_no:
            d["clause_no"] = self.clause_no
        if self.product_id:
            d["product_id"] = self.product_id
        return d

    def qdrant_payload(self) -> dict:
        d = self.es_doc()
        # Qdrant valid_from 은 datetime 인덱스 → KST 자정(qdrant-kb.json point_payload_example 형식)
        d["valid_from"] = f"{self.valid_from}T00:00:00+09:00"
        return d

    def embed_text(self) -> str:
        return f"{self.title}\n{self.body}"


def point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, chunk_id))


def split_paragraphs(text: str) -> list[str]:
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return [p.strip() for p in re.split(r"\n\s*\n", norm) if p.strip()]


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    if len(paragraph) <= max_chars:
        return [paragraph]
    out: list[str] = []
    cur = ""
    for sent in _SENT_END.split(paragraph):
        while len(sent) > max_chars:  # 문장 하나가 너무 길면 강제 절단
            if cur:
                out.append(cur)
                cur = ""
            out.append(sent[:max_chars])
            sent = sent[max_chars:]
        if not sent:
            continue
        cand = f"{cur} {sent}" if cur else sent
        if len(cand) <= max_chars:
            cur = cand
        else:
            out.append(cur)
            cur = sent
    if cur:
        out.append(cur)
    return out


def split_body(text: str, max_chars: int) -> list[str]:
    """문단 규칙으로 본문 조각 목록을 만든다. 빈 본문이면 []."""
    if max_chars < 1:
        raise ValueError("max_chars must be >= 1")
    paras = split_paragraphs(text)
    if not paras:
        return []
    joined = "\n\n".join(paras)
    if len(joined) <= max_chars:
        return [joined]
    pieces: list[str] = []
    cur = ""
    for p in paras:
        for part in _split_long(p, max_chars):
            cand = f"{cur}\n\n{part}" if cur else part
            if len(cand) <= max_chars:
                cur = cand
            else:
                pieces.append(cur)
                cur = part
    if cur:
        pieces.append(cur)
    return pieces


def _unit(base_id: str, body: str, max_chars: int, **meta) -> list[Chunk]:
    pieces = split_body(body, max_chars)
    if len(pieces) == 1:
        return [Chunk(chunk_id=base_id, body=pieces[0], **meta)]
    return [Chunk(chunk_id=f"{base_id}~{i}", body=p, **meta) for i, p in enumerate(pieces, start=1)]


def _load(seed_dir: Path, name: str):
    return json.loads((seed_dir / name).read_text(encoding="utf-8"))


def chunks_from_seed(seed: dict, max_chars: int = 800) -> list[Chunk]:
    """seed = {"policy_docs": [...], "faqs": [...], "brand_guide": {...}, "products": [...]}."""
    out: list[Chunk] = []
    for d in seed.get("policy_docs", []):
        for c in d.get("clauses", []):
            text = (c.get("text") or "").strip()
            if not text:
                continue
            body = f"{c['title']}. {text}" if c.get("title") else text
            out += _unit(f"{d['id']}#{c['no']}", body, max_chars, doc_id=d["id"], title=d["title"], doc_type="policy",
                         source=d["source"], valid_from=d["valid_from"], tags=list(d.get("tags", [])), clause_no=c["no"])
    for f in seed.get("faqs", []):
        out += _unit(f["id"], f"{f['question']} {f['answer']}", max_chars, doc_id=f["id"], title=f["question"],
                     doc_type="faq", source=f["source"], valid_from=f["valid_from"], tags=list(f.get("related_policy_ids", [])))
    bg = seed.get("brand_guide")
    if bg:
        parts = {
            "tone": " ".join(f"{k}: {v}" for k, v in bg.get("tone", {}).items()),
            "forbidden": "금지 표현: " + ", ".join(bg.get("forbidden_expressions", [])),
            # "채널 규칙" 청크 = 작성 규칙(rules) + 채널 규격(channels)
            "channels": "작성 규칙: " + " ".join(bg.get("rules", [])) + "\n\n채널 규격: "
                        + json.dumps(bg.get("channels", {}), ensure_ascii=False),
            "length": "길이: " + json.dumps(bg.get("length", {}), ensure_ascii=False),
        }
        for k, v in parts.items():
            out += _unit(f"{bg['id']}#{k}", v, max_chars, doc_id=bg["id"], title=bg["title"], doc_type="brand_guide",
                         source=bg["source"], valid_from=bg["valid_from"], tags=list(bg.get("tags", [])))
    for p in seed.get("products", []):
        body = " ".join(x for x in [p["name"], p.get("material", ""), " ".join(p.get("colors", [])),
                                    " ".join(p.get("tags", [])), p.get("description", "")] if x)
        out += _unit(p["id"], body, max_chars, doc_id=p["id"], title=p["name"], doc_type="product",
                     source=PRODUCT_SOURCE, valid_from=PRODUCT_VALID_FROM, tags=list(p.get("tags", [])), product_id=p["id"])
    ids = [c.chunk_id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chunk_id in seed")
    return out


def load_kb_seed(seed_dir: Path) -> dict:
    return {
        "policy_docs": _load(seed_dir, "policy_docs.json"),
        "faqs": _load(seed_dir, "faqs.json"),
        "brand_guide": _load(seed_dir, "brand_guide.json"),
        "products": _load(seed_dir, "products.json"),
    }


def load_graph_seed(seed_dir: Path) -> dict[str, list[dict]]:
    """neo4j-queries.cypher ingest_* 문장별 $rows(행 구조는 그 파일 주석)."""
    prods, promos = _load(seed_dir, "products.json"), _load(seed_dir, "promotions.json")
    return {
        "ingest_categories": [{"id": c["id"], "name": c["name"], "group_name": c.get("group_name")}
                              for c in _load(seed_dir, "categories.json")],
        "ingest_brands": [{"id": b["id"], "name": b["name"]} for b in _load(seed_dir, "brands.json")],
        "ingest_products": [{"id": p["id"], "name": p["name"], "price": p["price"], "material": p.get("material"),
                             "tags": p.get("tags", []), "category_id": p["category_id"], "brand_id": p["brand_id"]}
                            for p in prods],
        "ingest_pairs": [{"product_id": p["id"], "paired_product_id": q} for p in prods for q in p.get("pairs_with", [])],
        "ingest_promotions": [{k: pr.get(k) for k in ("id", "name", "discount_type", "discount_value", "starts_on",
                                                      "ends_on", "channel", "stackable")} for pr in promos],
        "ingest_promotion_targets":
            [{"promotion_id": pr["id"], "product_id": t, "category_id": None} for pr in promos for t in pr.get("product_ids", [])]
            + [{"promotion_id": pr["id"], "product_id": None, "category_id": t} for pr in promos for t in pr.get("category_ids", [])],
        "ingest_stores": [{"id": s["id"], "name": s["name"], "region": s.get("region"), "product_ids": s.get("product_ids", [])}
                          for s in _load(seed_dir, "stores.json")],
    }
