"""엔티티 매칭(가장 긴 일치·정규화)과 템플릿 선택."""
import pytest

from retrieval_service.entities import EntityDictionary, detect_intent, normalize, select_template

from conftest import SEED


@pytest.fixture(scope="module")
def ed():
    return EntityDictionary.from_seed(SEED)


def ids(ents):
    return [e.id for e in ents]


def test_normalize():
    assert normalize(" 린넨  레귤러\t셔츠 ") == "린넨레귤러셔츠"
    assert normalize("니트·가디건") == "니트가디건"
    assert normalize("Ｐ-1023") == "p1023"  # NFKC 전각 → 반각


@pytest.mark.parametrize("query, want_template, want_targets", [
    # 계약 예시(템플릿 설명) — "린넨 셔츠" 상품은 없고 카테고리 "셔츠" 가 잡힌다
    ("린넨 셔츠에 적용되는 프로모션", "category_promotions", ["C-SHIRT"]),
    # 가장 긴 일치: "셔츠"(카테고리)보다 "린넨 레귤러 셔츠"(P-1023)
    ("린넨 레귤러 셔츠에 적용되는 할인", "product_promotions", ["P-1023"]),
    # "린넨 레귤러 반팔 셔츠"(P-1021) 는 P-1023 이름을 포함하지 않으므로 P-1021 만
    ("린넨 레귤러 반팔 셔츠 세일해?", "product_promotions", ["P-1021"]),
    # 공백 없이 써도 같다(정규화)
    ("린넨레귤러셔츠 쿠폰 있어?", "product_promotions", ["P-1023"]),
    ("P-1023 할인", "product_promotions", ["P-1023"]),
    ("모달 차렵이불 세트 행사 중이야?", "product_promotions", ["P-1024"]),  # 괄호 (퀸) 없이
    ("린넨 레귤러 셔츠랑 같이 사면 좋은 바지", "product_co_purchase", ["P-1023"]),
    ("캐시미어 터치 가디건이랑 어울리는 거", "product_co_purchase", ["P-1012"]),
    ("리노앤코 상품은 어느 매장에 있어?", "brand_stores", ["B-LINO"]),
    ("이번 주 리빙 카테고리 쿠폰 중복 돼?", "category_promotions", ["C-BEDDING", "C-RUG"]),  # group_name 해석
    ("니트 할인", "category_promotions", ["C-KNIT"]),  # "니트·가디건" 조각
    ("온라인이랑 매장 할인 다른가요 셔츠", "category_promotions", ["C-SHIRT"]),  # 프로모션 > 매장
])
def test_template_selection(ed, query, want_template, want_targets):
    tpl, targets = select_template(query, ed.find(query))
    assert tpl == want_template
    assert ids(targets) == want_targets


def test_entity_not_found(ed):
    q = "오늘 날씨 어때?"
    assert ed.find(q) == []
    assert select_template(q, ed.find(q)) == ("none", [])


def test_entity_without_matching_intent_or_label(ed):
    assert select_template("셔츠 정보 알려줘", ed.find("셔츠 정보 알려줘"))[0] == "none"  # 의도 없음
    assert select_template("리노앤코 할인", ed.find("리노앤코 할인"))[0] == "none"  # 브랜드 프로모션 템플릿 없음
    assert select_template("셔츠 매장 어디", ed.find("셔츠 매장 어디"))[0] == "none"  # 매장 템플릿은 브랜드 필요


def test_multiple_entities_keep_question_order_and_dedupe(ed):
    q = "린넨 반팔 셔츠랑 린넨 레귤러 셔츠 할인, 린넨 반팔 셔츠 다시"
    ents = ed.find(q)
    assert ids(ents) == ["P-1003", "P-1023"]  # 겹치는 "셔츠"(카테고리) 없음, 중복 제거
    tpl, targets = select_template(q, ents)
    assert tpl == "product_promotions" and ids(targets) == ["P-1003", "P-1023"]


def test_mixed_labels_product_wins_for_promotion(ed):
    q = "리노앤코 린넨 레귤러 셔츠 할인"
    ents = ed.find(q)
    assert [(e.label, e.id) for e in ents] == [("Brand", "B-LINO"), ("Product", "P-1023")]
    assert ids(select_template(q, ents)[1]) == ["P-1023"]


def test_max_targets(ed):
    q = "린넨 반팔 셔츠, 린넨 레귤러 셔츠, 린넨 밴드카라 셔츠, 베이직 옥스포드 셔츠 할인"
    assert len(ed.find(q)) == 4
    assert ids(select_template(q, ed.find(q), max_targets=3)[1]) == ["P-1003", "P-1023", "P-1004"]


def test_longest_match_prefers_longer_overlapping_alias():
    ed = EntityDictionary(
        products=[{"id": "P-1", "name": "린넨 셔츠 원피스"}, {"id": "P-2", "name": "린넨 셔츠"}],
        categories=[{"id": "C-1", "name": "셔츠"}, {"id": "C-2", "name": "원피스"}], brands=[])
    assert ids(ed.find("린넨 셔츠 원피스 할인")) == ["P-1"]
    assert ids(ed.find("린넨 셔츠 할인")) == ["P-2"]
    assert ids(ed.find("셔츠 원피스")) == ["C-1", "C-2"]


@pytest.mark.parametrize("q, intent", [
    ("할인 있어?", "promotion"), ("같이 사면 좋은 거", "co_purchase"), ("어느 매장?", "store"),
    ("쿠폰 같이 쓸 수 있어?", "promotion"), ("소재가 뭐야", None),
])
def test_detect_intent(q, intent):
    assert detect_intent(q) == intent
