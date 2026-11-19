"""청킹 — 문단 분리·빈 문단·긴 문단 규칙·doc_id/chunk_id/point id 결정성. 설계서 §3.3 단위(77청크)."""
import re
import uuid
from collections import Counter

import pytest

from retrieval_service.chunking import (POINT_NAMESPACE, chunks_from_seed, load_graph_seed, load_kb_seed, point_id,
                                        split_body, split_paragraphs)

from conftest import SEED


def test_split_paragraphs_and_empty_paragraphs():
    assert split_paragraphs("첫 문단\n\n\n   \n\n둘째 문단\r\n\r\n셋째\n이어짐") == ["첫 문단", "둘째 문단", "셋째\n이어짐"]
    assert split_paragraphs("") == []
    assert split_paragraphs("  \n\n \t \n\n") == []
    assert split_paragraphs(None) == []


def test_short_body_is_single_piece():
    assert split_body("가.\n\n나.", 100) == ["가.\n\n나."]
    assert split_body("   ", 100) == []


def test_long_body_packs_paragraphs_under_limit():
    p1, p2, p3 = "가" * 300, "나" * 300, "다" * 300
    pieces = split_body(f"{p1}\n\n{p2}\n\n{p3}", 700)
    assert pieces == [f"{p1}\n\n{p2}", p3]
    assert all(len(p) <= 700 for p in pieces)


def test_long_single_paragraph_splits_on_sentences_then_hard_cut():
    sent = "가" * 90 + "."
    para = " ".join([sent] * 5)  # 5문장, 각 91자
    pieces = split_body(para, 200)
    assert pieces == [f"{sent} {sent}", f"{sent} {sent}", sent]
    hard = split_body("나" * 450, 200)  # 문장 끝이 없으면 200자에서 자른다
    assert [len(p) for p in hard] == [200, 200, 50]
    # 내용 손실 없음
    assert re.sub(r"\s", "", "".join(pieces)) == re.sub(r"\s", "", para)


def test_split_body_rejects_bad_limit():
    with pytest.raises(ValueError):
        split_body("a", 0)


def test_seed_chunks_follow_design_units():
    chunks = chunks_from_seed(load_kb_seed(SEED))
    assert len(chunks) == 77  # 23 + 20 + 4 + 30 (설계서 §3.3)
    assert Counter(c.doc_type for c in chunks) == {"policy": 23, "faq": 20, "brand_guide": 4, "product": 30}
    by = {c.chunk_id: c for c in chunks}
    for cid in ("POL-OMNI#제1조", "FAQ-01", "BG-TONE#forbidden", "P-1023"):
        assert cid in by
    omni = by["POL-OMNI#제1조"]
    assert (omni.doc_id, omni.clause_no, omni.doc_type) == ("POL-OMNI", "제1조", "policy")
    assert omni.es_doc()["valid_from"] == "2026-03-01" and omni.qdrant_payload()["valid_from"] == "2026-03-01T00:00:00+09:00"
    assert by["P-1023"].product_id == "P-1023" and "product_id" not in omni.es_doc()
    assert "clause_no" not in by["FAQ-01"].es_doc()
    assert "최저가" in by["BG-TONE#forbidden"].body
    assert "적용 채널" in by["BG-TONE#channels"].body  # rules 도 색인
    # ES strict 매핑 필드만 쓴다
    allowed = {"doc_id", "chunk_id", "title", "body", "doc_type", "source", "valid_from", "tags", "clause_no", "product_id"}
    assert all(set(c.es_doc()) <= allowed for c in chunks)


def test_ids_are_deterministic_across_runs():
    a = chunks_from_seed(load_kb_seed(SEED))
    b = chunks_from_seed(load_kb_seed(SEED))
    assert [(c.doc_id, c.chunk_id, c.body) for c in a] == [(c.doc_id, c.chunk_id, c.body) for c in b]
    assert len({c.chunk_id for c in a}) == len(a)
    pids = [point_id(c.chunk_id) for c in a]
    assert len(set(pids)) == len(a)
    # 프로세스·버전이 바뀌어도 같은 값(고정 네임스페이스 uuid5) — 값을 못 박아 둔다
    assert point_id("POL-OMNI#제1조") == "48228ef4-e925-52cb-9eb6-0fa1bf9f4a13"
    assert point_id("P-1023") == "bd29dcc7-8b3b-51d6-8edb-748b75f02cb9"
    assert uuid.UUID(pids[0]).version == 5 and point_id("x") == str(uuid.uuid5(POINT_NAMESPACE, "x"))


def test_long_clause_rule_and_empty_clause_in_seed_context():
    long_text = "\n\n".join(["가" * 500 + ".", "나" * 500 + ".", "다" * 100 + "."])
    seed = {"policy_docs": [{"id": "POL-X", "title": "시험", "valid_from": "2026-01-01", "source": "s", "tags": [],
                             "clauses": [{"no": "제1조", "title": "긴 조항", "text": long_text},
                                         {"no": "제2조", "title": "빈 조항", "text": "  \n\n "}]}]}
    chunks = chunks_from_seed(seed, max_chars=800)
    assert [c.chunk_id for c in chunks] == ["POL-X#제1조~1", "POL-X#제1조~2"]
    assert all(c.doc_id == "POL-X" and c.clause_no == "제1조" and len(c.body) <= 800 for c in chunks)
    assert chunks[0].body.startswith("긴 조항. ")


def test_duplicate_chunk_id_is_rejected():
    p = {"id": "P-1", "name": "a", "material": "", "colors": [], "tags": [], "description": "d"}
    with pytest.raises(ValueError):
        chunks_from_seed({"products": [p, dict(p)]})


def test_graph_seed_rows():
    rows = load_graph_seed(SEED)
    assert {k: len(v) for k, v in rows.items()} == {
        "ingest_categories": 6, "ingest_brands": 5, "ingest_products": 30, "ingest_pairs": 8,
        "ingest_promotions": 6, "ingest_promotion_targets": 10, "ingest_stores": 3}
    for t in rows["ingest_promotion_targets"]:
        assert (t["product_id"] is None) != (t["category_id"] is None)  # 정확히 하나
