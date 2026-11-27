"""W3-P8-01 배포 실측 회귀 — 재생성 때 표현만 바꾼 같은 문장이 반복되던 문제(Azure 2026-11-27, 반품 질문).

실제로 나간 세 문장(probe_s3): 2·3번째는 1번째와 같은 말이라 보내지 않아야 하고,
뜻이 다른 문장은 그대로 보내야 한다(과잉 차단 방지).
"""
from app.agents.workers import is_near_duplicate

SENT_1 = "반품 시 주문번호 확인 화면과 상품(택 포함)을 지참해야 합니다."
REPEAT_2 = "반품할 때는 주문번호 확인 화면과 상품(택 포함)을 지참해야 합니다."
REPEAT_3 = "주문번호 확인 화면과 상품(택 포함)을 지참해야 합니다."


def test_live_repeats_are_dropped():
    sent = {SENT_1}
    assert is_near_duplicate(REPEAT_2, sent)          # 앞부분 표현만 바뀜
    assert is_near_duplicate(REPEAT_3, sent)          # 앞부분을 뺀 같은 문장(통째로 포함)


def test_exact_and_punctuation_only_differences_are_dropped():
    assert is_near_duplicate("반품 시 주문번호 확인 화면과 상품(택 포함)을 지참해야 합니다", {SENT_1})
    assert is_near_duplicate("  ", {SENT_1})          # 빈 문장은 보내지 않음


def test_different_facts_still_pass():
    sent = {SENT_1}
    assert not is_near_duplicate("온라인에서 산 상품은 받은 날부터 7일 이내에 전국 매장에서 반품할 수 있습니다.", sent)
    assert not is_near_duplicate("린넨 레귤러 셔츠는 45,000원입니다.", {"린넨 반팔 셔츠는 36,000원입니다."})
    assert not is_near_duplicate("배송비는 무료입니다.", set())


def test_short_fragment_inside_long_sentence_is_not_a_duplicate():
    # 10자 미만 조각은 '통째로 포함' 규칙을 쓰지 않는다(짧은 공통어로 다른 사실을 막지 않게)
    assert not is_near_duplicate("반품 가능합니다.", {"교환은 7일 이내 매장에서 가능합니다. 반품 가능합니다 여부는 상품마다 다릅니다."})
