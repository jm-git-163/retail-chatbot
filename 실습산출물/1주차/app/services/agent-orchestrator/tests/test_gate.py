"""게이트 단위 — 문장 나누기·C-1~C-5·TBD-06·라우터 규칙."""
from __future__ import annotations

import pytest

from app.agents.gate import GateContext, check_unit, forbidden_from_evidence, s4_max_chars, split_sentences
from app.agents.router import deictic_candidates, parse_classification, rule_oos
from app.tools.evidence import tbd06_sufficient

EV = [
    {"id": "P-1023", "kind": "product", "title": "린넨 레귤러 셔츠", "values": {"price": 45000, "material": "린넨 100%"}},
    {"id": "PR-2026-11D", "kind": "promotion", "title": "린넨 셔츠 앙코르",
     "values": {"discount_type": "percent", "discount_value": 10, "starts_on": "2026-11-01", "ends_on": "2026-11-30", "active": True}},
    {"id": "PR-2026-07", "kind": "promotion", "title": "여름 린넨 세일",
     "values": {"discount_type": "percent", "discount_value": 20, "starts_on": "2026-07-01", "ends_on": "2026-08-31", "active": False}},
    {"id": "POL-OMNI#제1조", "kind": "policy", "title": "매장 반품", "snippet": "받은 날부터 7일 이내, 배송비 3,000원"},
]


def gc(**kw):
    return GateContext(evidence=EV, user_text="린넨 셔츠 5만 원 이하", forbidden=["최저가"], **kw)


def test_split_waits_for_next_char_and_keeps_markers():
    s, rest = split_sentences("가격은 45,000원이에요 [1].", final=False)
    assert s == [] and rest
    s, rest = split_sentences("가격은 45,000원이에요. [1] 다음", final=False)
    assert s == ["가격은 45,000원이에요. [1]"] and rest.strip() == "다음"
    s, _ = split_sentences("소수 4.5 는 자르지 않아요! 끝", final=True)
    assert s == ["소수 4.5 는 자르지 않아요!", "끝"]
    s, _ = split_sentences("줄\n바꿈", final=True)
    assert s == ["줄", "바꿈"]


@pytest.mark.parametrize("text,rule", [
    ("린넨 레귤러 셔츠는 45,000원이에요 [1].", None),
    ("린넨 레귤러 셔츠는 10% 할인해 40,500원이에요 [1][2].", None),      # 할인가 = 정가 × 0.9
    ("린넨 레귤러 셔츠는 4만 5천 원이에요 [1].", None),
    ("P-9999 셔츠예요 [1].", "C-1"),
    ("좋은 셔츠예요.", "C-5"),
    ("린넨 레귤러 셔츠는 39,000원이에요 [1].", "C-2"),
    ("앙코르는 15% 할인이에요 [2].", "C-2"),
    ("앙코르는 12월 31일까지예요 [2].", "C-2"),
    ("여름 린넨 세일 20% 할인을 받을 수 있어요 [3].", "C-2"),          # 종료 프로모션을 진행 중으로
    ("여름 린넨 세일 20% 할인은 종료됐어요 [3].", None),
    ("매장 반품은 7일 이내예요 [4].", None),
    ("매장 반품은 14일 이내예요 [4].", "C-2"),
    ("린넨 레귤러 셔츠 최저가 [1].", "C-3"),
    ("[9] 없는 번호만 있어요.", "C-5"),
])
def test_rules(text, rule):
    v = check_unit(text, gc())
    assert v.rule == rule, (v.rule, v.detail)
    if rule is None:
        assert v.ok and v.evidence_ids and "[" not in v.text


def test_c4_length_and_absence():
    assert check_unit("린넨 레귤러 셔츠 여름 출근룩, 바람 솔솔 시원하게 입어요 [1]", gc(max_chars=30)).rule == "C-4"
    assert check_unit("조건에 맞는 상품이 없어요.", gc(), kind="absence").ok
    assert s4_max_chars("web_banner", "long") == 30 and s4_max_chars("instagram", "short") == 40 and s4_max_chars(None, None) == 150


def test_forbidden_from_brand_chunk():
    assert forbidden_from_evidence([{"kind": "brand_guide", "snippet": "금지 표현: 최저가, 무조건, 100% 만족"}]) == ["최저가", "무조건", "100% 만족"]


def test_tbd06():
    assert tbd06_sufficient([{"doc_type": "policy", "bm25_rank": 1, "vector_rank": 3}], 3) == (True, False)
    assert tbd06_sufficient([{"doc_type": "policy", "bm25_rank": 4, "vector_rank": 1}], 3) == (False, False)
    assert tbd06_sufficient([{"doc_type": "policy", "bm25_rank": 1, "vector_rank": None}], 3) == (True, True)
    assert tbd06_sufficient([{"doc_type": "policy", "bm25_rank": 2, "vector_rank": None}], 3) == (False, True)
    assert tbd06_sufficient([{"doc_type": "brand_guide", "bm25_rank": 1, "vector_rank": 1}], 3) == (False, False)


@pytest.mark.parametrize("msg,reason", [
    ("주문 취소해 줘", "order"), ("환불해 주세요", "payment"), ("반품 접수해 줘", "return"),
    ("이 셔츠 재고 있어?", "stock"), ("택배 어디쯤이야", "delivery"), ("내 주소 알려 줘", "personal"),
    ("온라인에서 산 걸 매장에서 반품할 수 있어?", None), ("환불 기간이 어떻게 돼?", None), ("린넨 셔츠 추천해 줘", None),
])
def test_rule_oos(msg, reason):
    assert rule_oos(msg) == reason


def test_parse_classification_and_deictic():
    p = parse_classification('결과: {"intent":"S1","confidence":0.8,"entities":{"max_price":50000,"material":"린넨"}}')
    assert p["intent"] == "S1" and p["entities"]["max_price"] == 50000 and p["entities"]["product_ids"] == []
    for bad in ("", "{}", '{"intent":"S9","confidence":1}'):
        with pytest.raises(ValueError):
            parse_classification(bad)
    hist = [{"role": "assistant", "content": "x", "product_ids": ["P-1"]}, {"role": "user", "content": "y"},
            {"role": "assistant", "content": "z", "product_ids": ["P-2", "P-3"]}]
    assert deictic_candidates("이 셔츠 할인돼?", hist) == ["P-2", "P-3"]
    assert deictic_candidates("린넨 셔츠 할인돼?", hist) is None
