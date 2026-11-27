package com.moa.retail.catalog.seed;

import java.time.LocalDate;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/** app/data/seed/*.json 의 읽기 모델(적재에 쓰는 필드만, 나머지는 무시). */
public final class SeedModels {

	private SeedModels() {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedCategory(String id, String name, @JsonProperty("group_name") String groupName,
			@JsonProperty("parent_id") String parentId) {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedBrand(String id, String name, String description) {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedProduct(String id, String name, String description, Integer price,
			@JsonProperty("category_id") String categoryId, @JsonProperty("brand_id") String brandId, String material,
			List<String> materials, List<String> colors, List<String> tags, @JsonProperty("image_url") String imageUrl,
			@JsonProperty("pairs_with") List<String> pairsWith) {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedPromotion(String id, String name, @JsonProperty("discount_type") String discountType,
			@JsonProperty("discount_value") Integer discountValue, @JsonProperty("starts_on") LocalDate startsOn,
			@JsonProperty("ends_on") LocalDate endsOn, String channel, Boolean stackable, String conditions,
			@JsonProperty("product_ids") List<String> productIds,
			@JsonProperty("category_ids") List<String> categoryIds) {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedStore(String id, String name, String region, @JsonProperty("product_ids") List<String> productIds) {
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedClause(String no, String title, String text) {
	}

	/** policy_docs.json 의 원소와 brand_guide.json(단일 객체) 둘 다 이 모양으로 읽는다. */
	@JsonIgnoreProperties(ignoreUnknown = true)
	public record SeedPolicyDoc(String id, String title, @JsonProperty("doc_type") String docType,
			@JsonProperty("valid_from") LocalDate validFrom, String source, List<String> tags,
			List<SeedClause> clauses) {
	}

}
