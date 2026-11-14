package com.moa.retail.catalog;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.moa.retail.catalog.support.SeedFixture;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/** 카테고리·매장·정책 문서 메타. */
class ReferenceApiTest extends IntegrationTestBase {

	@Test
	void categoriesMatchSeed() {
		Resp r = get("/api/catalog/categories");
		assertThat(r.status()).isEqualTo(200);
		List<Map<String, Object>> seed = SeedFixture.list("categories.json");
		assertThat(r.list()).hasSize(seed.size());
		for (Map<String, Object> c : seed) {
			Map<String, Object> got = r.list()
				.stream()
				.filter((m) -> c.get("id").equals(m.get("id")))
				.findFirst()
				.orElseThrow();
			assertThat(got).containsEntry("name", c.get("name"));
			// parent_id 는 nullable — null 이어도 키가 있어야 한다
			assertThat(got).containsKey("parent_id");
			assertThat(got.get("parent_id")).isEqualTo(c.get("parent_id"));
			assertThat(got).doesNotContainKey("group_name");
		}
	}

	@Test
	void storesMatchSeedAndFilterByProduct() {
		List<Map<String, Object>> seed = SeedFixture.stores();
		Resp all = get("/api/catalog/stores");
		assertThat(all.status()).isEqualTo(200);
		assertThat(all.total()).isEqualTo(seed.size());
		for (Map<String, Object> s : seed) {
			Map<String, Object> got = all.items()
				.stream()
				.filter((m) -> s.get("id").equals(m.get("id")))
				.findFirst()
				.orElseThrow();
			assertThat(got).containsEntry("name", s.get("name")).containsEntry("region", s.get("region"));
			assertThat(got.get("product_ids")).isEqualTo(SeedFixture.strings(s, "product_ids").stream().sorted().toList());
		}

		Set<String> stocked = new HashSet<>();
		seed.forEach((s) -> stocked.addAll(SeedFixture.strings(s, "product_ids")));
		for (String productId : List.of("P-1023", "P-1028", "P-1001")) {
			List<String> expected = seed.stream()
				.filter((s) -> SeedFixture.strings(s, "product_ids").contains(productId))
				.map((s) -> (String) s.get("id"))
				.sorted()
				.toList();
			assertThat(expected).isNotEmpty();
			Resp r = get("/api/catalog/stores", "productId", productId);
			assertThat(r.itemIds()).as(productId).isEqualTo(expected);
			assertThat(r.total()).isEqualTo(expected.size());
		}
		String notStocked = SeedFixture.products()
			.stream()
			.map((p) -> (String) p.get("id"))
			.filter((id) -> !stocked.contains(id))
			.findFirst()
			.orElseThrow();
		Resp none = get("/api/catalog/stores", "productId", notStocked);
		assertThat(none.items()).isEmpty();
		assertThat(none.total()).isZero();
	}

	@Test
	void storesPaging() {
		List<String> allIds = SeedFixture.stores().stream().map((s) -> (String) s.get("id")).sorted().toList();
		List<String> collected = new ArrayList<>();
		collected.addAll(get("/api/catalog/stores", "size", "2", "page", "0").itemIds());
		collected.addAll(get("/api/catalog/stores", "size", "2", "page", "1").itemIds());
		assertThat(collected).isEqualTo(allIds);
		assertThat(get("/api/catalog/stores", "size", "101").status()).isEqualTo(400);
	}

	@Test
	void policyDocMetaListAndFilter() {
		List<Map<String, Object>> policies = SeedFixture.list("policy_docs.json");
		Resp all = get("/api/catalog/policies");
		assertThat(all.status()).isEqualTo(200);
		assertThat(all.total()).isEqualTo(policies.size() + 1); // + brand_guide.json
		long policyCount = policies.stream().filter((d) -> "policy".equals(d.get("doc_type"))).count();
		assertThat(get("/api/catalog/policies", "docType", "policy").total()).isEqualTo(policyCount);
		Resp bg = get("/api/catalog/policies", "docType", "brand_guide");
		assertThat(bg.itemIds()).containsExactly((String) ((Map<?, ?>) SeedFixture.read("brand_guide.json")).get("id"));
		assertThat(all.items()).allSatisfy((m) -> assertThat(m).containsOnlyKeys("id", "title", "doc_type", "valid_from", "source"));
		Resp bad = get("/api/catalog/policies", "docType", "faq");
		assertThat(bad.status()).isEqualTo(400);
		assertThat(bad.json()).containsEntry("code", "BAD_REQUEST");
	}

	@Test
	void policyDocDetailMatchesSeedAndNotFound() {
		for (Map<String, Object> d : SeedFixture.list("policy_docs.json")) {
			Resp r = get("/api/catalog/policies/" + d.get("id"));
			assertThat(r.status()).isEqualTo(200);
			for (String key : List.of("id", "title", "doc_type", "valid_from", "source")) {
				assertThat(r.json().get(key)).as(d.get("id") + "." + key).isEqualTo(d.get(key));
			}
		}
		Resp missing = get("/api/catalog/policies/POL-NOPE");
		assertThat(missing.status()).isEqualTo(404);
		assertThat(missing.json()).containsEntry("code", "NOT_FOUND");
	}

}
