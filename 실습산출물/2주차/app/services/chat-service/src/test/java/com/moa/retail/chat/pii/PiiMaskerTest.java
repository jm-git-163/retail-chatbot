package com.moa.retail.chat.pii;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import static org.assertj.core.api.Assertions.assertThat;

/** 개인정보 6종 × 2건(NFR-04 측정 방식과 같은 구성) + 오탐 방지. */
class PiiMaskerTest {

	private final PiiMasker masker = new PiiMasker();

	@ParameterizedTest
	@CsvSource(delimiter = '|', value = { "연락처는 010-1234-5678 입니다|010-1234-5678|[전화번호]",
			"집전화 02-345-6789 로 주세요|02-345-6789|[전화번호]",
			"메일 hong.gildong@example.com 로 보내 주세요|hong.gildong@example.com|[이메일]",
			"영수증은 a_b+c@test.co.kr 로|a_b+c@test.co.kr|[이메일]",
			"주민번호 900101-1234567 확인해 주세요|900101-1234567|[주민등록번호]",
			"제 주민등록번호는 0303034123456 이에요|0303034123456|[주민등록번호]",
			"카드 1234-5678-9012-3456 결제 취소|1234-5678-9012-3456|[카드번호]",
			"카드번호 1234 5678 9012 3456 입니다|1234 5678 9012 3456|[카드번호]",
			"주문번호: 20261114-000123 배송 언제 와요|20261114-000123|[주문번호]",
			"ORD-20261114001 주문 취소해 주세요|ORD-20261114001|[주문번호]",
			"서울특별시 강남구 테헤란로 123 으로 보내 주세요|서울특별시 강남구 테헤란로 123|[주소]",
			"경기도 성남시 분당구 판교역로 235 에 살아요|경기도 성남시 분당구 판교역로 235|[주소]" })
	void 개인정보를_마스킹한다(String input, String secret, String token) {
		PiiMasker.Result result = this.masker.mask(input);
		assertThat(result.masked()).isTrue();
		assertThat(result.text()).doesNotContain(secret).contains(token);
	}

	@ParameterizedTest
	@ValueSource(strings = { "여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘", "P-1023 린넨 셔츠, 여름 세일 20% 넣어서 인스타 캡션 3개",
			"온라인에서 산 걸 매장에서 반품할 수 있어?", "45000원짜리 셔츠 2개면 얼마야" })
	void 일반_질문은_바꾸지_않는다(String input) {
		PiiMasker.Result result = this.masker.mask(input);
		assertThat(result.masked()).isFalse();
		assertThat(result.text()).isEqualTo(input);
	}

}
