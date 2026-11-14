package com.moa.retail.catalog;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import com.moa.retail.catalog.support.SeedFixture;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

import static org.assertj.core.api.Assertions.assertThat;

/** 상품 검색·상세·페이징·400. 기대값은 SeedFixture 가 시드 JSON 으로 계산한다. */
class ProductApiTest extends IntegrationTestBase {

	/** (q, categoryId, material, color, minPrice, maxPrice) 조합. */
	static Stream<Arguments> combos() {
		return Stream.of(Arguments.of(null, "C-SHIRT", "린넨", null, null, 50000), // S1 대표 질문
				Arguments.of("셔츠", null, null, null, null, null), Arguments.of("린넨", null, null, null, 40000, null),
				Arguments.of(null, "C-BEDDING", null, null, 100000, 199999),
				Arguments.of(null, "C-SHIRT", null, "화이트", null, null),
				Arguments.of(null, null, "면", null, null, 40000), Arguments.of("니트", "C-KNIT", null, null, 40000, 60000),
				Arguments.of(null, null, null, "베이지", null, null),
				Arguments.of(null, "C-NOPE", null, null, null, null), Arguments.of("100%", null, null, null, null, null));
	}

	@ParameterizedTest
	@MethodSource("combos")
	void searchMatchesSeedComputedExpectation(String q, String categoryId, String material, String color,
			Integer minPrice, Integer maxPrice) {
		List<String> expected = SeedFixture.expectedProductIds(q, categoryId, material, color, minPrice, maxPrice);
		Resp r = get("/api/catalog/products", params(q, categoryId, material, color, minPrice, maxPrice, "100"));
		assertThat(r.status()).isEqualTo(200);
		assertThat(r.itemIds()).isEqualTo(expected);
		assertThat(r.total()).isEqualTo(expected.size());
		assertThat(r.json()).containsEntry("page", 0).containsEntry("size", 100);
	}

	/** 조합 대부분이 결과를 내야 의미 있는 검사다(빈 결과끼리 같아서 통과하는 것 방지). */
	@Test
	void combosAreNotVacuous() {
		long nonEmpty = combos().map(Arguments::get)
			.filter((a) -> !SeedFixture.expectedProductIds((String) a[0], (String) a[1], (String) a[2], (String) a[3],
					(Integer) a[4], (Integer) a[5])
				.isEmpty())
			.count();
		assertThat(nonEmpty).isGreaterThanOrEqualTo(7);
	}

	/** 데이터설계서 §5.2 S1 시드 근거와 교차 확인: 린넨 셔츠 ≤ 50,000 = P-1003·P-1021·P-1023, P-1004(58,000)는 제외. */
	@Test
	void s1ScenarioCrossCheck() {
		Resp r = get("/api/catalog/products", "categoryId", "C-SHIRT", "material", "린넨", "maxPrice", "50000");
		assertThat(r.itemIds()).containsExactly("P-1003", "P-1021", "P-1023").doesNotContain("P-1004");
	}

	/** 음성 검증: 다른 조건의 기대값과는 실제 응답이 달라야 한다(단언이 실패할 수 있는 구조). */
	@Test
	void assertionIsDiscriminating() {
		List<String> at50k = SeedFixture.expectedProductIds(null, "C-SHIRT", "린넨", null, null, 50000);
		List<String> at40k = SeedFixture.expectedProductIds(null, "C-SHIRT", "린넨", null, null, 40000);
		assertThat(at50k).isNotEqualTo(at40k);
		Resp r = get("/api/catalog/products", "categoryId", "C-SHIRT", "material", "린넨", "maxPrice", "50000");
		assertThat(r.itemIds()).isNotEqualTo(at40k);
	}

	@Test
	void pagingCoversAllProductsInIdOrderWithoutDuplicates() {
		List<String> all = SeedFixture.expectedProductIds(null, null, null, null, null, null);
		int size = 7;
		List<String> collected = new ArrayList<>();
		int pages = (all.size() + size - 1) / size;
		for (int page = 0; page < pages; page++) {
			Resp r = get("/api/catalog/products", "page", String.valueOf(page), "size", String.valueOf(size));
			assertThat(r.status()).isEqualTo(200);
			assertThat(r.total()).isEqualTo(all.size());
			assertThat(r.json()).containsEntry("page", page).containsEntry("size", size);
			int expectedCount = Math.min(size, all.size() - page * size);
			assertThat(r.items()).hasSize(expectedCount);
			collected.addAll(r.itemIds());
		}
		assertThat(collected).isEqualTo(all);
		Resp beyond = get("/api/catalog/products", "page", String.valueOf(pages), "size", String.valueOf(size));
		assertThat(beyond.items()).isEmpty();
		assertThat(beyond.total()).isEqualTo(all.size());
	}

	@Test
	void defaultPagingIsPage0Size20() {
		Resp r = get("/api/catalog/products");
		assertThat(r.json()).containsEntry("page", 0).containsEntry("size", 20);
		assertThat(r.items()).hasSize(Math.min(20, SeedFixture.products().size()));
	}

	@Test
	void productDetailMatchesSeed() {
		Map<String, Object> seed = SeedFixture.products()
			.stream()
			.filter((p) -> "P-1023".equals(p.get("id")))
			.findFirst()
			.orElseThrow();
		Resp r = get("/api/catalog/products/P-1023");
		assertThat(r.status()).isEqualTo(200);
		Map<String, Object> body = r.json();
		for (String key : List.of("id", "name", "description", "price", "category_id", "brand_id", "material", "colors",
				"tags", "image_url")) {
			assertThat(body.get(key)).as(key).isEqualTo(seed.get(key));
		}
		assertThat(body).doesNotContainKeys("materials", "pairs_with", "created_at");
	}

	@Test
	void productDetailNotFound() {
		Resp r = get("/api/catalog/products/P-9999");
		assertThat(r.status()).isEqualTo(404);
		assertThat(r.json()).containsEntry("code", "NOT_FOUND").containsKey("message");
		assertThat(r.json().get("request_id")).isEqualTo(r.header("X-Request-Id"));
	}

	static Stream<Arguments> badParams() {
		return Stream.of(Arguments.of((Object) new String[] { "maxPrice", "-1" }),
				Arguments.of((Object) new String[] { "minPrice", "-5" }),
				Arguments.of((Object) new String[] { "maxPrice", "abc" }),
				Arguments.of((Object) new String[] { "size", "0" }),
				Arguments.of((Object) new String[] { "size", "101" }),
				Arguments.of((Object) new String[] { "page", "-1" }),
				Arguments.of((Object) new String[] { "page", "x" }),
				Arguments.of((Object) new String[] { "minPrice", "60000", "maxPrice", "50000" }));
	}

	@ParameterizedTest
	@MethodSource("badParams")
	void invalidParametersReturn400Problem(String[] kv) {
		Resp r = get("/api/catalog/products", kv);
		assertThat(r.status()).isEqualTo(400);
		assertThat(r.json()).containsEntry("code", "BAD_REQUEST").containsKey("message").containsKey("request_id");
	}

	/**
	 * 가격 경계(F5): 시드에 가격이 경계값과 정확히 같은 상품이 있어야 {@code <=}/{@code >=} 가 {@code <}/{@code >} 로 바뀐 것을 잡는다.
	 * 경계값은 시드에서 가장 많이 겹치는 가격을 골라 쓴다(현재 시드 기준 45,000원 3개).
	 */
	@Test
	void priceBoundsAreInclusive() {
		Map<Integer, Long> byPrice = SeedFixture.products()
			.stream()
			.collect(java.util.stream.Collectors.groupingBy((p) -> ((Number) p.get("price")).intValue(),
					java.util.stream.Collectors.counting()));
		int boundary = byPrice.entrySet()
			.stream()
			.max(Map.Entry.<Integer, Long>comparingByValue().thenComparing(Map.Entry.comparingByKey()))
			.orElseThrow()
			.getKey();
		List<String> atBoundary = SeedFixture.products()
			.stream()
			.filter((p) -> ((Number) p.get("price")).intValue() == boundary)
			.map((p) -> (String) p.get("id"))
			.sorted()
			.toList();
		assertThat(atBoundary).hasSizeGreaterThanOrEqualTo(2);
		String b = String.valueOf(boundary);

		// maxPrice = 경계: 경계 가격 상품 포함
		List<String> maxExpected = SeedFixture.expectedProductIds(null, null, null, null, null, boundary);
		Resp max = get("/api/catalog/products", "maxPrice", b, "size", "100");
		assertThat(max.itemIds()).isEqualTo(maxExpected).containsAll(atBoundary);
		assertThat(max.total()).isEqualTo(maxExpected.size());

		// minPrice = 경계: 경계 가격 상품 포함
		List<String> minExpected = SeedFixture.expectedProductIds(null, null, null, null, boundary, null);
		Resp min = get("/api/catalog/products", "minPrice", b, "size", "100");
		assertThat(min.itemIds()).isEqualTo(minExpected).containsAll(atBoundary);
		assertThat(min.total()).isEqualTo(minExpected.size());

		// minPrice = maxPrice = 경계: 정확히 경계 가격 상품만
		List<String> exactExpected = SeedFixture.expectedProductIds(null, null, null, null, boundary, boundary);
		assertThat(exactExpected).isEqualTo(atBoundary);
		Resp exact = get("/api/catalog/products", "minPrice", b, "maxPrice", b, "size", "100");
		assertThat(exact.itemIds()).isEqualTo(atBoundary);
		assertThat(exact.total()).isEqualTo(atBoundary.size());
	}

	@Test
	void boundaryValuesAreAccepted() {
		assertThat(get("/api/catalog/products", "size", "100").status()).isEqualTo(200);
		assertThat(get("/api/catalog/products", "size", "1").items()).hasSize(1);
		assertThat(get("/api/catalog/products", "maxPrice", "0").total()).isZero();
	}

	private static String[] params(String q, String categoryId, String material, String color, Integer minPrice,
			Integer maxPrice, String size) {
		List<String> kv = new ArrayList<>();
		add(kv, "q", q);
		add(kv, "categoryId", categoryId);
		add(kv, "material", material);
		add(kv, "color", color);
		add(kv, "minPrice", (minPrice != null) ? minPrice.toString() : null);
		add(kv, "maxPrice", (maxPrice != null) ? maxPrice.toString() : null);
		add(kv, "size", size);
		return kv.toArray(String[]::new);
	}

	private static void add(List<String> kv, String key, String value) {
		if (value != null) {
			kv.add(key);
			kv.add(value);
		}
	}

}
