package com.moa.retail.catalog;

import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import com.moa.retail.catalog.support.SeedFixture;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.assertj.core.api.Assertions.assertThat;

/** 진행 중 프로모션: 주입한 Clock·activeAt 기준 KST 경계(시작일 00:00, 종료일 23:59:59, 다음날 00:00) 판정. */
class PromotionApiTest extends IntegrationTestBase {

	private List<String> activeIds(String... kv) {
		String[] withSize = new String[kv.length + 2];
		System.arraycopy(kv, 0, withSize, 0, kv.length);
		withSize[kv.length] = "size";
		withSize[kv.length + 1] = "100";
		Resp r = get("/api/catalog/promotions", withSize);
		assertThat(r.status()).isEqualTo(200);
		assertThat(r.items()).allSatisfy((item) -> assertThat(item).containsEntry("active", true));
		assertThat(r.total()).isEqualTo(r.items().size());
		return r.itemIds();
	}

	@Test
	void defaultClockListsSeedActivePromotions() {
		List<String> expected = SeedFixture.expectedActivePromotionIds(DEFAULT_NOW, null, null, null);
		assertThat(activeIds()).isEqualTo(expected);
		// 데이터설계서 §5.3 교차 확인: 2026-11-14 진행 중 4건
		assertThat(expected).hasSize(4);
	}

	@ParameterizedTest
	@ValueSource(strings = { "2026-11-09T23:59:59+09:00", "2026-11-10T00:00:00+09:00", "2026-11-23T23:59:59+09:00",
			"2026-11-24T00:00:00+09:00", "2026-11-23T14:59:59Z", "2026-11-23T15:00:00Z", "2026-11-30T23:59:59+09:00",
			"2026-12-01T00:00:00+09:00", "2026-11-30T15:30:00Z", "2026-06-30T23:59:59+09:00" })
	void clockDrivenListMatchesSeedAtInstant(String at) {
		Instant instant = OffsetDateTime.parse(at).toInstant();
		this.clock.set(instant);
		assertThat(activeIds()).as(at).isEqualTo(SeedFixture.expectedActivePromotionIds(instant, null, null, null));
	}

	/** 시드의 모든 프로모션에 대해 경계 4점을 시드 날짜에서 만들어 판정한다(시작 1초 전·시작 00:00·종료 23:59:59·다음날 00:00 KST). */
	@Test
	void everyPromotionBoundaryIsKstInclusive() {
		for (Map<String, Object> promo : SeedFixture.promotions()) {
			String id = (String) promo.get("id");
			LocalDate start = LocalDate.parse((String) promo.get("starts_on"));
			LocalDate end = LocalDate.parse((String) promo.get("ends_on"));
			Instant startAt = start.atStartOfDay(SeedFixture.KST).toInstant();
			Instant endLast = end.atTime(23, 59, 59).atZone(SeedFixture.KST).toInstant();
			Instant nextDay = end.plusDays(1).atStartOfDay(SeedFixture.KST).toInstant();

			this.clock.set(startAt.minusSeconds(1));
			assertThat(activeIds()).as(id + " 시작 1초 전").doesNotContain(id);
			this.clock.set(startAt);
			assertThat(activeIds()).as(id + " 시작일 00:00 KST").contains(id);
			this.clock.set(endLast);
			assertThat(activeIds()).as(id + " 종료일 23:59:59 KST").contains(id);
			this.clock.set(nextDay);
			assertThat(activeIds()).as(id + " 다음날 00:00 KST").doesNotContain(id);
		}
	}

	/** 음성 검증: 경계 전후 기대값이 실제로 달라야 경계 테스트가 의미가 있다. */
	@Test
	void boundaryExpectationsDiffer() {
		Instant endLast = OffsetDateTime.parse("2026-11-23T23:59:59+09:00").toInstant();
		Instant nextDay = OffsetDateTime.parse("2026-11-24T00:00:00+09:00").toInstant();
		List<String> before = SeedFixture.expectedActivePromotionIds(endLast, null, null, null);
		List<String> after = SeedFixture.expectedActivePromotionIds(nextDay, null, null, null);
		assertThat(before).isNotEqualTo(after);
		this.clock.set(nextDay);
		assertThat(activeIds()).isNotEqualTo(before);
	}

	@Test
	void activeAtParameterOverridesClock() {
		this.clock.set(OffsetDateTime.parse("2027-01-01T12:00:00+09:00").toInstant());
		assertThat(activeIds()).isEmpty();
		Instant at = OffsetDateTime.parse("2026-11-23T23:59:59+09:00").toInstant();
		List<String> expected = SeedFixture.expectedActivePromotionIds(at, null, null, null);
		assertThat(activeIds("activeAt", "2026-11-23T23:59:59+09:00")).isEqualTo(expected);
		assertThat(activeIds("activeAt", "2026-11-23T14:59:59Z")).isEqualTo(expected);
		// '+' 를 인코딩하지 않고 보낸 경우(공백으로 디코딩됨)도 같은 시각으로 해석
		Resp raw = getRaw(baseUrl() + "/api/catalog/promotions?size=100&activeAt=2026-11-23T23:59:59+09:00", Map.of());
		assertThat(raw.status()).isEqualTo(200);
		assertThat(raw.itemIds()).isEqualTo(expected);
		Instant next = OffsetDateTime.parse("2026-11-24T00:00:00+09:00").toInstant();
		assertThat(activeIds("activeAt", "2026-11-23T15:00:00Z"))
			.isEqualTo(SeedFixture.expectedActivePromotionIds(next, null, null, null));
	}

	@Test
	void filtersByProductCategoryAndChannel() {
		List<String[]> cases = new ArrayList<>();
		cases.add(new String[] { "productId", "P-1023" });
		cases.add(new String[] { "productId", "P-1012" });
		cases.add(new String[] { "productId", "P-1024" });
		cases.add(new String[] { "categoryId", "C-BEDDING" });
		cases.add(new String[] { "categoryId", "C-RUG" });
		cases.add(new String[] { "categoryId", "C-SHIRT" });
		cases.add(new String[] { "channel", "online" });
		cases.add(new String[] { "channel", "store" });
		cases.add(new String[] { "channel", "all" });
		int nonEmpty = 0;
		for (String[] c : cases) {
			String channel = c[0].equals("channel") ? c[1] : null;
			String productId = c[0].equals("productId") ? c[1] : null;
			String categoryId = c[0].equals("categoryId") ? c[1] : null;
			List<String> expected = SeedFixture.expectedActivePromotionIds(DEFAULT_NOW, channel, productId, categoryId);
			assertThat(activeIds(c)).as(String.join("=", c)).isEqualTo(expected);
			nonEmpty += expected.isEmpty() ? 0 : 1;
		}
		assertThat(nonEmpty).isGreaterThanOrEqualTo(7);
		List<String> combined = SeedFixture.expectedActivePromotionIds(DEFAULT_NOW, "online", "P-1023", null);
		assertThat(activeIds("channel", "online", "productId", "P-1023")).isEqualTo(combined);
	}

	@Test
	void promotionDetailReportsActiveFlagAndTargets() {
		for (Map<String, Object> seed : SeedFixture.promotions()) {
			String id = (String) seed.get("id");
			Resp r = get("/api/catalog/promotions/" + id);
			assertThat(r.status()).isEqualTo(200);
			Map<String, Object> body = r.json();
			for (String key : List.of("id", "name", "discount_type", "discount_value", "starts_on", "ends_on", "channel",
					"stackable", "conditions")) {
				assertThat(body.get(key)).as(id + "." + key).isEqualTo(seed.get(key));
			}
			assertThat(body.get("product_ids")).as(id).isEqualTo(sorted(SeedFixture.strings(seed, "product_ids")));
			assertThat(body.get("category_ids")).as(id).isEqualTo(sorted(SeedFixture.strings(seed, "category_ids")));
			assertThat(body.get("active")).as(id).isEqualTo(SeedFixture.activeAt(seed, DEFAULT_NOW));
		}
		// 종료된 프로모션 상세(AC-FR05-2): active=false 로 조회된다
		Resp ended = get("/api/catalog/promotions/PR-2026-07");
		assertThat(ended.json()).containsEntry("active", false);
		this.clock.set(OffsetDateTime.parse("2026-08-31T23:59:59+09:00").toInstant());
		assertThat(get("/api/catalog/promotions/PR-2026-07").json()).containsEntry("active", true);
		this.clock.set(OffsetDateTime.parse("2026-09-01T00:00:00+09:00").toInstant());
		assertThat(get("/api/catalog/promotions/PR-2026-07").json()).containsEntry("active", false);
	}

	@Test
	void promotionDetailNotFound() {
		Resp r = get("/api/catalog/promotions/PR-0000-X");
		assertThat(r.status()).isEqualTo(404);
		assertThat(r.json()).containsEntry("code", "NOT_FOUND");
	}

	@ParameterizedTest
	@ValueSource(strings = { "channel=web", "activeAt=yesterday", "activeAt=2026-13-01T00:00:00Z", "size=0", "page=-1" })
	void invalidParametersReturn400(String kv) {
		String[] parts = kv.split("=", 2);
		Resp r = get("/api/catalog/promotions", parts[0], parts[1]);
		assertThat(r.status()).isEqualTo(400);
		assertThat(r.json()).containsEntry("code", "BAD_REQUEST");
	}

	private static List<String> sorted(List<String> in) {
		return in.stream().sorted().toList();
	}

}
