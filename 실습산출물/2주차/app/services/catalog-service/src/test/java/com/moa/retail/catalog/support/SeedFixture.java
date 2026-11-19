package com.moa.retail.catalog.support;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;

/**
 * 시드 정본 JSON(app/data/seed)을 테스트가 직접 읽어 기대값을 계산한다 — 기대 ID·건수를 테스트 코드에 하드코딩하지 않기 위해서.
 * 위치는 build.gradle 이 넘기는 시스템 속성 test.seed.dir.
 */
@SuppressWarnings("unchecked")
public final class SeedFixture {

	public static final ZoneId KST = ZoneId.of("Asia/Seoul");

	private static final ObjectMapper MAPPER = JsonMapper.builder().build();

	private SeedFixture() {
	}

	public static Path dir() {
		String dir = System.getProperty("test.seed.dir");
		Objects.requireNonNull(dir, "시스템 속성 test.seed.dir 이 없습니다(build.gradle test 태스크)");
		return Path.of(dir);
	}

	public static Object read(String file) {
		try {
			return MAPPER.readValue(Files.readString(dir().resolve(file)), Object.class);
		}
		catch (IOException ex) {
			throw new IllegalStateException(ex);
		}
	}

	public static List<Map<String, Object>> list(String file) {
		return (List<Map<String, Object>>) read(file);
	}

	public static List<Map<String, Object>> products() {
		return list("products.json");
	}

	public static List<Map<String, Object>> promotions() {
		return list("promotions.json");
	}

	public static List<Map<String, Object>> stores() {
		return list("stores.json");
	}

	public static List<String> strings(Map<String, Object> row, String key) {
		Object v = row.get(key);
		return (v == null) ? List.of() : (List<String>) v;
	}

	/** 시드 파일에서 직접 센 catalog 테이블별 기대 건수(적재 규칙: W1-P3-02 check_data.py inserts 와 같음). */
	public static Map<String, Long> expectedCounts() {
		Map<String, Long> c = new LinkedHashMap<>();
		List<Map<String, Object>> products = products();
		List<Map<String, Object>> promotions = promotions();
		List<Map<String, Object>> stores = stores();
		c.put("category", (long) list("categories.json").size());
		c.put("brand", (long) list("brands.json").size());
		c.put("product", (long) products.size());
		c.put("product_pair", products.stream().mapToLong((p) -> strings(p, "pairs_with").size()).sum());
		c.put("promotion", (long) promotions.size());
		c.put("promotion_product", promotions.stream()
			.mapToLong((p) -> strings(p, "product_ids").size() + strings(p, "category_ids").size())
			.sum());
		c.put("store", (long) stores.size());
		c.put("store_product", stores.stream().mapToLong((s) -> strings(s, "product_ids").size()).sum());
		Object brandGuide = read("brand_guide.json");
		c.put("policy_doc", list("policy_docs.json").size() + ((brandGuide instanceof Map) ? 1L : 0L));
		return c;
	}

	// ---- 상품 검색 기대값 -------------------------------------------------------------------------

	public static List<String> expectedProductIds(String q, String categoryId, String material, String color,
			Integer minPrice, Integer maxPrice) {
		List<String> ids = new ArrayList<>();
		for (Map<String, Object> p : products()) {
			int price = ((Number) p.get("price")).intValue();
			if (q != null && !(containsIgnoreCase((String) p.get("name"), q)
					|| containsIgnoreCase((String) p.get("description"), q))) {
				continue;
			}
			if (categoryId != null && !categoryId.equals(p.get("category_id"))) {
				continue;
			}
			if (material != null && !strings(p, "materials").contains(material)) {
				continue;
			}
			if (color != null && strings(p, "colors").stream().noneMatch((c) -> containsIgnoreCase(c, color))) {
				continue;
			}
			if (minPrice != null && price < minPrice) {
				continue;
			}
			if (maxPrice != null && price > maxPrice) {
				continue;
			}
			ids.add((String) p.get("id"));
		}
		ids.sort(null);
		return ids;
	}

	private static boolean containsIgnoreCase(String haystack, String needle) {
		return haystack != null && haystack.toLowerCase(Locale.ROOT).contains(needle.toLowerCase(Locale.ROOT));
	}

	// ---- 프로모션 기대값 -------------------------------------------------------------------------

	/** 진행 중 판정: at 의 KST 날짜가 [starts_on, ends_on] 안(시작일 00:00 ~ 종료일 23:59:59 KST). */
	public static boolean activeAt(Map<String, Object> promo, Instant at) {
		LocalDate d = at.atZone(KST).toLocalDate();
		LocalDate s = LocalDate.parse((String) promo.get("starts_on"));
		LocalDate e = LocalDate.parse((String) promo.get("ends_on"));
		return !d.isBefore(s) && !d.isAfter(e);
	}

	public static List<String> expectedActivePromotionIds(Instant at, String channel, String productId,
			String categoryId) {
		Map<String, String> categoryOf = new LinkedHashMap<>();
		products().forEach((p) -> categoryOf.put((String) p.get("id"), (String) p.get("category_id")));
		Set<String> channels = (channel == null) ? Set.of("online", "store", "all")
				: switch (channel) {
					case "online" -> Set.of("online", "all");
					case "store" -> Set.of("store", "all");
					default -> Set.of("all");
				};
		List<String> ids = new ArrayList<>();
		for (Map<String, Object> pr : promotions()) {
			if (!activeAt(pr, at) || !channels.contains(pr.get("channel"))) {
				continue;
			}
			List<String> pids = strings(pr, "product_ids");
			List<String> cids = strings(pr, "category_ids");
			if (productId != null && !(pids.contains(productId) || cids.contains(categoryOf.get(productId)))) {
				continue;
			}
			if (categoryId != null
					&& !(cids.contains(categoryId) || pids.stream().anyMatch((p) -> categoryId.equals(categoryOf.get(p))))) {
				continue;
			}
			ids.add((String) pr.get("id"));
		}
		ids.sort(null);
		return ids;
	}

}
