package com.moa.retail.chat.pii;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.stereotype.Component;

/**
 * 개인정보 6종(전화번호·이메일·주민등록번호·카드번호·주소·주문번호, 요구사항 정본 용어 정의) 감지·마스킹(AC-FR17-2, NFR-04).
 * 1주차는 정규식 휴리스틱이다 — 주소는 "시/도 + 시/군/구 + 로/길 + 번호" 형태만 잡는다(한계는 검증 기록에 남긴다).
 * 순서가 중요하다: 주민등록번호 → 카드번호 → 전화번호(긴 숫자열을 먼저 소비).
 */
@Component
public class PiiMasker {

	private record Rule(Pattern pattern, String replacement) {
	}

	private static final List<Rule> RULES = List.of(
			new Rule(Pattern.compile("[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)+"), "[이메일]"),
			new Rule(Pattern.compile("(?<!\\d)\\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\\d|3[01])\\s?-?\\s?[1-8]\\d{6}(?!\\d)"), "[주민등록번호]"),
			new Rule(Pattern.compile("(?<!\\d)\\d{4}[- ]?\\d{4}[- ]?\\d{4}[- ]?\\d{4}(?!\\d)"), "[카드번호]"),
			new Rule(Pattern.compile("(?<!\\d)01[016789][- .]?\\d{3,4}[- .]?\\d{4}(?!\\d)"), "[전화번호]"),
			new Rule(Pattern.compile("(?<!\\d)0\\d{1,2}-\\d{3,4}-\\d{4}(?!\\d)"), "[전화번호]"),
			new Rule(Pattern.compile("(주문\\s*번호\\s*[:：]?\\s*)[A-Za-z0-9-]{4,}"), "$1[주문번호]"),
			new Rule(Pattern.compile("(?i)(?<![A-Za-z0-9])ORD-?\\d{6,}"), "[주문번호]"),
			new Rule(Pattern.compile(
					"[가-힣]{2,}(?:특별시|광역시|특별자치시|특별자치도|시|도)\\s+[가-힣]{1,}(?:시|군|구)(?:\\s+[가-힣]{1,}(?:구))?\\s+[가-힣0-9]{1,}(?:로|길)\\s*\\d+(?:-\\d+)?(?:\\s*\\d+동)?(?:\\s*\\d+호)?"),
					"[주소]"));

	public Result mask(String text) {
		if (text == null || text.isEmpty()) {
			return new Result(text, false);
		}
		String out = text;
		boolean masked = false;
		for (Rule rule : RULES) {
			Matcher m = rule.pattern().matcher(out);
			if (m.find()) {
				masked = true;
				out = m.replaceAll(rule.replacement());
			}
		}
		return new Result(out, masked);
	}

	/**
	 * @param text 마스킹된 문자열
	 * @param masked 하나 이상 마스킹했는지(message.pii_masked, AgentRequest.pii_masked)
	 */
	public record Result(String text, boolean masked) {
	}

}
