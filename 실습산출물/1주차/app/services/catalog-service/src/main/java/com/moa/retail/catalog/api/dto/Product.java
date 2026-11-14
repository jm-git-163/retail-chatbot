package com.moa.retail.catalog.api.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 Product. 정규화 소재(materials)·group_name 은 계약에 없어 노출하지 않는다. */
@Schema(name = "Product")
public record Product(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, example = "P-1023") String id,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String name,
		String description,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, description = "원") Integer price,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) @JsonProperty("category_id") String categoryId,
		@JsonProperty("brand_id") String brandId,
		String material,
		List<String> colors,
		List<String> tags,
		@JsonProperty("image_url") String imageUrl) {
}
