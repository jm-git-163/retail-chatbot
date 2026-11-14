"""1주차 합성 시드 데이터 생성기(W1-P3-02).

모든 데이터는 합성이다. 회사·브랜드·매장 이름은 가상이며 실제 개인정보를 포함하지 않는다.
기준일: 2026-11-14(KST) — 진행 중·종료·시작 전 프로모션이 모두 있도록 날짜를 잡았다.
시드의 프로모션 상태는 날짜에 따라 바뀐다(유효 기간·고정 시계 정책은 W1-P3-02 데이터설계서 §5.3).

사용: python app/tools/gen_seed.py            # app/data/seed/*.json 생성(같은 입력 → 같은 바이트, 줄끝 LF)
      python app/tools/gen_seed.py --verify   # 쓰지 않고 새로 만든 바이트와 디스크 파일의 sha256 비교(다르면 종료 코드 1)
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "seed"

# group_name: 상위 묶음(의류·리빙). 질문 속 "리빙 카테고리" = group_name '리빙' 인 카테고리(침구·러그) — 설계서 §5.2
CATEGORIES = [
    {"id": "C-SHIRT", "name": "셔츠", "group_name": "의류", "parent_id": None},
    {"id": "C-PANTS", "name": "바지", "group_name": "의류", "parent_id": None},
    {"id": "C-KNIT", "name": "니트·가디건", "group_name": "의류", "parent_id": None},
    {"id": "C-DRESS", "name": "원피스", "group_name": "의류", "parent_id": None},
    {"id": "C-BEDDING", "name": "침구", "group_name": "리빙", "parent_id": None},
    {"id": "C-RUG", "name": "러그·홈데코", "group_name": "리빙", "parent_id": None},
]

BRANDS = [
    {"id": "B-MOA", "name": "모아베이직", "description": "매일 입는 기본 의류"},
    {"id": "B-LINO", "name": "리노앤코", "description": "린넨·면 소재 전문"},
    {"id": "B-DAILY", "name": "데일리핏", "description": "출근·외출용 단정한 핏"},
    {"id": "B-POGEUN", "name": "포근한방", "description": "침구·패브릭"},
    {"id": "B-TERRA", "name": "테라리빙", "description": "러그·홈데코"},
]

# (id, 이름, 카테고리, 브랜드, 가격, 소재, 색상, 태그, 설명)
_P = [
    ("P-1001", "베이직 옥스포드 셔츠", "C-SHIRT", "B-MOA", 39000, "면 100%", ["화이트", "스카이블루"], ["출근", "사계절"], "구김이 적은 옥스포드 원단의 기본 셔츠."),
    ("P-1002", "스트라이프 오버핏 셔츠", "C-SHIRT", "B-MOA", 42000, "면 100%", ["네이비 스트라이프"], ["캐주얼", "봄", "가을"], "여유 있는 핏의 줄무늬 셔츠."),
    ("P-1003", "린넨 반팔 셔츠", "C-SHIRT", "B-LINO", 36000, "린넨 100%", ["베이지", "화이트"], ["여름", "출근", "통기성"], "통기성이 좋은 반팔 린넨 셔츠."),
    ("P-1004", "린넨 밴드카라 셔츠", "C-SHIRT", "B-LINO", 58000, "린넨 100%", ["오트밀", "카키"], ["여름", "외출"], "밴드카라 디자인의 긴팔 린넨 셔츠."),
    ("P-1005", "구김 방지 슬림 셔츠", "C-SHIRT", "B-DAILY", 49000, "면 70%·폴리에스터 30%", ["화이트", "라이트그레이"], ["출근", "구김 방지", "사계절"], "출근용 구김 방지 가공 셔츠."),
    ("P-1006", "와이드 슬랙스", "C-PANTS", "B-DAILY", 52000, "폴리에스터 65%·레이온 35%", ["블랙", "차콜"], ["출근", "사계절"], "허리 밴딩이 있는 와이드 핏 슬랙스."),
    ("P-1007", "린넨 이지 팬츠", "C-PANTS", "B-LINO", 45000, "린넨 55%·면 45%", ["베이지", "네이비"], ["여름", "통기성"], "가볍게 입는 린넨 혼방 밴딩 팬츠."),
    ("P-1008", "스트레이트 데님", "C-PANTS", "B-MOA", 55000, "면 98%·스판덱스 2%", ["미디엄 블루"], ["캐주얼", "사계절"], "일자 핏 기본 데님."),
    ("P-1009", "코튼 치노 팬츠", "C-PANTS", "B-MOA", 39000, "면 97%·스판덱스 3%", ["베이지", "올리브"], ["캐주얼", "출근"], "적당한 신축성의 치노 팬츠."),
    ("P-1010", "세미와이드 기모 슬랙스", "C-PANTS", "B-DAILY", 59000, "폴리에스터 80%·레이온 20%", ["차콜", "브라운"], ["겨울", "출근", "기모"], "안쪽 기모로 따뜻한 겨울 슬랙스."),
    ("P-1011", "울 블렌드 라운드 니트", "C-KNIT", "B-MOA", 49000, "울 30%·아크릴 70%", ["아이보리", "그레이"], ["겨울", "가을"], "부드러운 울 혼방 라운드넥 니트."),
    ("P-1012", "캐시미어 터치 가디건", "C-KNIT", "B-DAILY", 69000, "아크릴 60%·나일론 40%", ["카멜", "블랙"], ["가을", "겨울", "출근"], "캐시미어 같은 촉감의 V넥 가디건."),
    ("P-1013", "꽈배기 크루넥 니트", "C-KNIT", "B-MOA", 54000, "아크릴 80%·울 20%", ["크림", "네이비"], ["겨울"], "꽈배기 짜임의 두툼한 니트."),
    ("P-1014", "면 니트 베스트", "C-KNIT", "B-LINO", 35000, "면 100%", ["오트밀"], ["봄", "가을", "레이어드"], "셔츠 위에 입는 면 니트 조끼."),
    ("P-1015", "하프넥 리브 니트", "C-KNIT", "B-DAILY", 45000, "레이온 70%·나일론 30%", ["블랙", "버건디"], ["가을", "겨울", "출근"], "몸에 붙는 하프넥 골지 니트."),
    ("P-1016", "린넨 셔츠 원피스", "C-DRESS", "B-LINO", 79000, "린넨 100%", ["베이지"], ["여름", "외출"], "허리 끈이 있는 셔츠형 린넨 원피스."),
    ("P-1017", "플리츠 미디 원피스", "C-DRESS", "B-DAILY", 89000, "폴리에스터 100%", ["네이비", "블랙"], ["출근", "사계절"], "주름이 잡힌 미디 길이 원피스."),
    ("P-1018", "니트 롱 원피스", "C-DRESS", "B-MOA", 72000, "아크릴 70%·나일론 30%", ["그레이", "브라운"], ["겨울"], "발목까지 오는 니트 원피스."),
    ("P-1019", "코튼 체크 원피스", "C-DRESS", "B-MOA", 59000, "면 100%", ["레드 체크"], ["봄", "가을"], "잔잔한 체크 무늬 면 원피스."),
    ("P-1020", "슬리브리스 린넨 원피스", "C-DRESS", "B-LINO", 65000, "린넨 100%", ["화이트", "블랙"], ["여름"], "민소매 린넨 원피스."),
    ("P-1021", "린넨 레귤러 반팔 셔츠", "C-SHIRT", "B-LINO", 32000, "린넨 100%", ["화이트"], ["여름", "캐주얼", "통기성"], "레귤러 핏 반팔 린넨 셔츠."),
    ("P-1022", "옥스포드 버튼다운 셔츠", "C-SHIRT", "B-DAILY", 44000, "면 100%", ["화이트", "핑크"], ["출근", "봄", "가을"], "버튼다운 칼라 출근용 셔츠."),
    ("P-1023", "린넨 레귤러 셔츠", "C-SHIRT", "B-LINO", 45000, "린넨 100%", ["화이트", "스카이블루", "베이지"], ["여름", "출근", "통기성"], "출근에도 입기 좋은 긴팔 레귤러 핏 린넨 셔츠."),
    ("P-1024", "모달 차렵이불 세트(퀸)", "C-BEDDING", "B-POGEUN", 129000, "모달 50%·면 50%", ["아이보리", "그레이"], ["사계절", "세트", "선물"], "이불 1·베개 커버 2 구성의 차렵 세트."),
    ("P-1025", "구스 다운 이불(퀸)", "C-BEDDING", "B-POGEUN", 189000, "겉감 면 100%·충전재 구스 다운 80%", ["화이트"], ["겨울", "선물"], "가볍고 따뜻한 구스 다운 이불."),
    ("P-1026", "60수 순면 침구 세트(슈퍼싱글)", "C-BEDDING", "B-POGEUN", 99000, "면 100%", ["화이트", "민트"], ["사계절", "세트"], "이불 커버·매트리스 커버·베개 커버 세트."),
    ("P-1027", "극세사 겨울 이불 세트(킹)", "C-BEDDING", "B-POGEUN", 149000, "폴리에스터 100%", ["베이지", "차콜"], ["겨울", "세트", "선물"], "보온성이 좋은 극세사 이불 세트."),
    ("P-1028", "워셔블 코튼 러그(140×200)", "C-RUG", "B-TERRA", 69000, "면 100%", ["아이보리", "라이트베이지"], ["세탁 가능", "원룸", "밝은 색"], "세탁기로 빨 수 있는 면 러그."),
    ("P-1029", "사이잘 느낌 원형 러그(150)", "C-RUG", "B-TERRA", 85000, "폴리프로필렌 100%", ["내추럴"], ["원형", "거실"], "물에 강한 원형 러그."),
    ("P-1030", "극세사 극세모 러그(160×230)", "C-RUG", "B-TERRA", 99000, "폴리에스터 100%", ["크림", "그레이"], ["겨울", "거실", "밝은 색"], "푹신한 극세모 거실 러그."),
]

PAIRS = [  # (A, B) — 함께 구매 추천(PAIRS_WITH, 양방향으로 저장하지 않고 A→B 한 방향)
    ("P-1023", "P-1006"), ("P-1023", "P-1007"), ("P-1003", "P-1007"), ("P-1005", "P-1006"),
    ("P-1012", "P-1017"), ("P-1011", "P-1009"), ("P-1024", "P-1028"), ("P-1027", "P-1030"),
]

PROMOTIONS = [
    {"id": "PR-2026-07", "name": "여름 린넨 세일", "discount_type": "percent", "discount_value": 20,
     "starts_on": "2026-07-01", "ends_on": "2026-08-31", "channel": "all", "stackable": False,
     "conditions": "셔츠 카테고리 전 상품, 쿠폰 중복 불가", "product_ids": [], "category_ids": ["C-SHIRT"]},
    {"id": "PR-2026-11A", "name": "니트 위크", "discount_type": "percent", "discount_value": 15,
     "starts_on": "2026-11-10", "ends_on": "2026-11-23", "channel": "online", "stackable": True,
     "conditions": "온라인 주문 한정, 장바구니 쿠폰과 중복 가능", "product_ids": [], "category_ids": ["C-KNIT"]},
    {"id": "PR-2026-11B", "name": "침구 교체 시즌", "discount_type": "amount", "discount_value": 20000,
     "starts_on": "2026-11-01", "ends_on": "2026-11-30", "channel": "all", "stackable": False,
     "conditions": "대상 세트 상품 1개당 20,000원 할인", "product_ids": ["P-1024", "P-1026", "P-1027"], "category_ids": []},
    {"id": "PR-2026-11C", "name": "매장 전용 러그 기획전", "discount_type": "percent", "discount_value": 10,
     "starts_on": "2026-11-07", "ends_on": "2026-12-07", "channel": "store", "stackable": True,
     "conditions": "오프라인 매장 결제 한정", "product_ids": [], "category_ids": ["C-RUG"]},
    {"id": "PR-2026-11D", "name": "린넨 셔츠 앙코르", "discount_type": "percent", "discount_value": 10,
     "starts_on": "2026-11-01", "ends_on": "2026-11-30", "channel": "online", "stackable": True,
     "conditions": "온라인 주문 한정", "product_ids": ["P-1023", "P-1004"], "category_ids": []},
    {"id": "PR-2026-12", "name": "연말 감사 쿠폰", "discount_type": "percent", "discount_value": 12,
     "starts_on": "2026-12-15", "ends_on": "2026-12-31", "channel": "all", "stackable": False,
     "conditions": "원피스·바지 카테고리, 1인 1회", "product_ids": [], "category_ids": ["C-DRESS", "C-PANTS"]},
]

STORES = [
    {"id": "S-GANGNAM", "name": "모아리빙 강남점", "region": "서울",
     "product_ids": ["P-1001", "P-1005", "P-1006", "P-1011", "P-1012", "P-1017", "P-1023", "P-1024", "P-1028", "P-1030"]},
    {"id": "S-HAEUNDAE", "name": "모아리빙 해운대점", "region": "부산",
     "product_ids": ["P-1003", "P-1007", "P-1016", "P-1020", "P-1021", "P-1023", "P-1029"]},
    {"id": "S-PANGYO", "name": "모아리빙 판교점", "region": "경기",
     "product_ids": ["P-1002", "P-1009", "P-1010", "P-1013", "P-1015", "P-1025", "P-1026", "P-1027", "P-1028"]},
]


def clause(no, title, text):
    return {"no": no, "title": title, "text": text}


POLICY_DOCS = [
    {"id": "POL-SHIP", "title": "배송 정책", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["배송"], "clauses": [
        clause("제1조", "배송 기간", "결제 완료 후 영업일 기준 1~3일 안에 출고하며, 출고 후 보통 1~2일 안에 도착한다."),
        clause("제2조", "배송비", "주문 금액 50,000원 이상은 무료 배송, 50,000원 미만은 배송비 3,000원이다."),
        clause("제3조", "출고 지연", "재고 사정으로 출고가 3영업일을 넘으면 문자로 안내하고 주문 취소를 선택할 수 있다.")]},
    {"id": "POL-SHIP-REMOTE", "title": "제주·도서산간 배송", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["배송", "제주", "도서산간"], "clauses": [
        clause("제1조", "추가 배송비", "제주는 3,000원, 그 밖의 도서산간 지역은 5,000원의 추가 배송비가 붙는다. 무료 배송 주문에도 추가 배송비는 부과된다."),
        clause("제2조", "배송 기간", "제주·도서산간은 일반 지역보다 1~3일 더 걸릴 수 있다.")]},
    {"id": "POL-EXCHANGE", "title": "교환 정책", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["교환"], "clauses": [
        clause("제1조", "교환 신청 기간", "상품을 받은 날부터 7일 이내에 교환을 신청할 수 있다."),
        clause("제2조", "교환 배송비", "단순 변심(사이즈·색상 변경)에 따른 교환은 왕복 배송비 6,000원을 고객이 부담한다. 상품 하자·오배송은 회사가 부담한다."),
        clause("제3조", "교환 불가", "착용 흔적이 있거나 택을 제거한 상품, 고객 요청으로 맞춤 제작한 상품은 교환할 수 없다.")]},
    {"id": "POL-RETURN", "title": "반품(청약철회) 정책", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["반품", "청약철회"], "clauses": [
        clause("제1조", "반품 신청 기간", "상품을 받은 날부터 7일 이내에 반품(청약철회)을 신청할 수 있다."),
        clause("제2조", "반품 배송비", "택배로 단순 변심 반품할 때는 반품 배송비 3,000원을 고객이 부담한다. 무료 배송으로 받은 주문은 최초 배송비 3,000원을 합한 6,000원을 부담한다. 매장 반품은 POL-OMNI 제1조를 따른다."),
        clause("제3조", "반품 불가", "착용·사용 흔적이 있거나 택을 제거해 상품 가치가 크게 떨어진 경우 반품할 수 없다.")]},
    {"id": "POL-REFUND", "title": "환불 처리", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["환불", "반품"], "clauses": [
        clause("제1조", "환불 시점", "반품 상품이 물류센터에 도착해 검수를 마친 날부터 3영업일 안에 환불한다."),
        clause("제2조", "환불 수단", "결제한 수단으로 환불한다. 카드 결제는 카드사 사정에 따라 취소 반영에 3~5영업일이 더 걸릴 수 있다.")]},
    {"id": "POL-OMNI", "title": "온라인 구매 상품의 매장 반품·교환", "doc_type": "policy", "valid_from": "2026-03-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["반품", "교환", "매장", "온라인"], "clauses": [
        clause("제1조", "매장 반품", "온라인에서 산 상품은 받은 날부터 7일 이내에 전국 모아리빙 매장에서 반품할 수 있다. 매장 반품은 반품 배송비가 없고, 무료 배송으로 받은 주문이어도 최초 배송비 3,000원을 차감하지 않는다."),
        clause("제2조", "매장 교환", "매장 교환은 그 매장에 같은 상품의 재고가 있을 때만 가능하다. 재고가 없으면 온라인 교환으로 안내한다."),
        clause("제3조", "준비물", "주문번호를 확인할 수 있는 화면과 상품(택 포함)을 가져와야 한다."),
        clause("제4조", "매장 구매 상품", "매장에서 산 상품은 구매 매장 또는 다른 매장에서 영수증 지참 시 7일 이내 반품할 수 있으며, 온라인으로는 반품할 수 없다.")]},
    {"id": "POL-COUPON", "title": "쿠폰·프로모션 중복 사용", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["쿠폰", "프로모션", "할인"], "clauses": [
        clause("제1조", "중복 사용", "프로모션 안내에 '중복 가능'으로 표시된 경우에만 장바구니 쿠폰과 함께 쓸 수 있다. 할인율이 다른 프로모션 둘을 한 상품에 겹쳐 적용하지 않고 더 큰 할인 하나만 적용한다."),
        clause("제2조", "채널", "온라인 전용 프로모션은 매장에서, 매장 전용 프로모션은 온라인에서 적용되지 않는다."),
        clause("제3조", "반품 시 쿠폰", "쿠폰을 쓴 주문을 전체 반품하면 쿠폰은 유효기간 안에서 다시 발급된다.")]},
    {"id": "POL-DEFECT", "title": "상품 하자·오배송 처리", "doc_type": "policy", "valid_from": "2026-01-01", "source": "모아리빙 고객센터 정책(합성)",
     "tags": ["하자", "오배송", "교환", "반품"], "clauses": [
        clause("제1조", "신청 기간", "상품 하자나 오배송은 받은 날부터 3개월 이내, 그 사실을 안 날부터 30일 이내에 교환·반품을 신청할 수 있다."),
        clause("제2조", "비용", "하자·오배송에 따른 배송비는 모두 회사가 부담한다."),
        clause("제3조", "색상 차이", "모니터 환경에 따른 약간의 색상 차이는 하자가 아니며 단순 변심 기준을 따른다. 상품 정보와 명백히 다른 색상은 오배송으로 본다.")]},
]

BRAND_GUIDE = {
    "id": "BG-TONE", "title": "모아리빙 브랜드 톤 가이드", "doc_type": "brand_guide", "valid_from": "2026-01-01",
    "source": "모아리빙 마케팅팀(합성)", "tags": ["브랜드", "톤", "카피"],
    "tone": {
        "기본": "따뜻하고 담백하게. 과장하지 않고 생활 속 장면으로 말한다.",
        "산뜻": "짧은 문장, 계절감 있는 단어, 느낌표는 한 번까지.",
        "차분": "존댓말, 정보 중심, 감탄사와 이모지 없음.",
    },
    "forbidden_expressions": ["최저가", "무조건", "100% 만족", "역대급", "파격", "완판 임박", "단 하루"],
    "rules": [
        "가격·할인율·기간은 상품·프로모션 데이터의 값만 쓴다.",
        "할인 문구에는 적용 채널(온라인/매장)과 기간을 함께 쓴다.",
        "경쟁사 이름과 비교 표현을 쓰지 않는다.",
    ],
    "channels": {
        "instagram": {"max_chars": 150, "hashtags_max": 5, "emoji_max": 2},
        "web_banner": {"max_chars": 30, "hashtags_max": 0, "emoji_max": 0},
    },
    "length": {"short": "40자 이내", "medium": "41~90자", "long": "91~150자"},
}

FAQS = [
    ("FAQ-01", "온라인에서 산 걸 매장에서 반품할 수 있나요?", "받은 날부터 7일 이내라면 전국 매장에서 반품할 수 있고, 매장 반품은 반품 배송비가 없습니다. 무료 배송으로 받은 주문이어도 최초 배송비 3,000원을 차감하지 않습니다.", ["POL-OMNI"]),
    ("FAQ-02", "단순 변심으로 교환하면 배송비는 누가 내나요?", "사이즈·색상 변경 같은 단순 변심 교환은 왕복 배송비 6,000원을 고객님이 부담합니다.", ["POL-EXCHANGE"]),
    ("FAQ-03", "주문하면 며칠 만에 받나요?", "결제 후 영업일 1~3일 안에 출고되고, 출고 후 보통 1~2일 안에 도착합니다.", ["POL-SHIP"]),
    ("FAQ-04", "제주도도 배송 기간이 같나요?", "제주·도서산간은 1~3일 더 걸릴 수 있고, 제주는 추가 배송비 3,000원이 붙습니다.", ["POL-SHIP-REMOTE"]),
    ("FAQ-05", "무료 배송 기준이 얼마인가요?", "주문 금액 50,000원 이상이면 무료 배송입니다.", ["POL-SHIP"]),
    ("FAQ-06", "반품 신청은 언제까지 가능한가요?", "상품을 받은 날부터 7일 이내에 신청할 수 있습니다.", ["POL-RETURN"]),
    ("FAQ-07", "환불은 언제 들어오나요?", "반품 상품 검수 후 3영업일 안에 결제 수단으로 환불되며, 카드 취소 반영에 3~5영업일이 더 걸릴 수 있습니다.", ["POL-REFUND"]),
    ("FAQ-08", "사진과 색이 달라요. 반품되나요?", "모니터 차이 정도의 색감 차이는 단순 변심 기준을 따르고, 상품 정보와 명백히 다른 색상은 오배송으로 처리합니다.", ["POL-DEFECT", "POL-RETURN"]),
    ("FAQ-09", "택을 떼었는데 교환할 수 있나요?", "택을 제거했거나 착용 흔적이 있으면 교환·반품이 어렵습니다.", ["POL-EXCHANGE", "POL-RETURN"]),
    ("FAQ-10", "불량 상품을 받았어요.", "하자 상품은 받은 날부터 3개월, 안 날부터 30일 이내에 신청할 수 있고 배송비는 회사가 부담합니다.", ["POL-DEFECT"]),
    ("FAQ-11", "쿠폰이랑 할인 행사를 같이 쓸 수 있나요?", "'중복 가능'으로 표시된 프로모션만 장바구니 쿠폰과 함께 쓸 수 있습니다.", ["POL-COUPON"]),
    ("FAQ-12", "온라인 할인을 매장에서도 받을 수 있나요?", "온라인 전용 프로모션은 매장에서 적용되지 않습니다. 매장 전용 행사도 온라인에는 적용되지 않습니다.", ["POL-COUPON"]),
    ("FAQ-13", "매장에서 산 옷을 온라인으로 반품할 수 있나요?", "매장 구매 상품은 영수증을 가지고 7일 이내에 매장에서만 반품할 수 있습니다.", ["POL-OMNI"]),
    ("FAQ-14", "매장 반품할 때 무엇을 가져가야 하나요?", "주문번호를 확인할 수 있는 화면과 택이 붙은 상품을 가져오시면 됩니다.", ["POL-OMNI"]),
    ("FAQ-15", "반품하면 배송비가 얼마인가요?", "택배로 단순 변심 반품하면 3,000원이고, 무료 배송으로 받은 주문은 최초 배송비를 합해 6,000원입니다.", ["POL-RETURN"]),
    ("FAQ-16", "쿠폰 쓴 주문을 반품하면 쿠폰은요?", "전체 반품하면 쿠폰은 유효기간 안에서 다시 발급됩니다.", ["POL-COUPON"]),
    ("FAQ-17", "출고가 늦어지면 어떻게 되나요?", "출고가 3영업일을 넘으면 문자로 안내드리며 주문 취소를 선택하실 수 있습니다.", ["POL-SHIP"]),
    ("FAQ-18", "매장에서 다른 사이즈로 바꿀 수 있나요?", "그 매장에 같은 상품 재고가 있을 때만 매장 교환이 가능하고, 없으면 온라인 교환으로 안내합니다.", ["POL-OMNI"]),
    ("FAQ-19", "오배송 받았을 때 배송비는요?", "오배송에 따른 배송비는 모두 회사가 부담합니다.", ["POL-DEFECT"]),
    ("FAQ-20", "도서산간 지역 추가 배송비는 얼마인가요?", "제주 외 도서산간 지역은 추가 배송비 5,000원이 붙고, 무료 배송 주문에도 부과됩니다.", ["POL-SHIP-REMOTE"]),
]


def materials(m: str) -> list[str]:
    """표시용 소재 문자열 → 정규화 소재 목록(catalog.product.materials). '겉감 면 100%·충전재 구스 다운 80%' → ['면', '구스 다운']"""
    out = []
    for part in m.split("·"):
        name = re.sub(r"\s*\d+%$", "", part.strip())
        name = re.sub(r"^(겉감|충전재)\s+", "", name)
        if name and name not in out:
            out.append(name)
    return out


def build() -> dict[str, object]:
    products = [{"id": i, "name": n, "category_id": c, "brand_id": b, "price": p, "material": m, "materials": materials(m), "colors": col,
                 "tags": t, "description": d, "image_url": f"/images/products/{i}.jpg",
                 "pairs_with": [y for x, y in PAIRS if x == i]}
                for i, n, c, b, p, m, col, t, d in _P]
    faqs = [{"id": i, "question": q, "answer": a, "related_policy_ids": r, "doc_type": "faq",
             "source": "모아리빙 자주 묻는 질문(합성)", "valid_from": "2026-01-01"} for i, q, a, r in FAQS]
    return {
        "categories.json": CATEGORIES, "brands.json": BRANDS, "products.json": products,
        "promotions.json": PROMOTIONS, "stores.json": STORES, "policy_docs.json": POLICY_DOCS,
        "faqs.json": faqs, "brand_guide.json": BRAND_GUIDE,
    }


def render(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")  # 줄끝 LF 고정(OS 무관)


def write(path: Path, data) -> None:
    path.write_text(render(data).decode("utf-8"), encoding="utf-8", newline="\n")


def verify() -> int:
    """디스크 파일과 새로 만든 바이트의 sha256 비교표(재현성 증적)."""
    ok = True
    print("| 파일 | 디스크 sha256(앞 16자) | 재생성 sha256(앞 16자) | 디스크 CR 바이트 | 판정 |\n|---|---|---|---|---|")
    for name, data in build().items():
        new = render(data)
        path = OUT / name
        old = path.read_bytes() if path.exists() else b""
        h_old, h_new = hashlib.sha256(old).hexdigest(), hashlib.sha256(new).hexdigest()
        same, cr = h_old == h_new, old.count(b"\r")
        ok &= same
        print(f"| {name} | {h_old[:16]} | {h_new[:16]} | {cr} | {'같음' if same else '다름'} |")
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if "--verify" in argv:
        return verify()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in build().items():
        write(OUT / name, data)
        n = len(data) if isinstance(data, list) else 1
        print(f"{name}: {n}  sha256={hashlib.sha256(render(data)).hexdigest()[:16]}")
    gk = OUT / ".gitkeep"
    if gk.exists():
        gk.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
