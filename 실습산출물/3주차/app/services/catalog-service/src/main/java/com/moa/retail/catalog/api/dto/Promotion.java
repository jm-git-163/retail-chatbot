package com.moa.retail.catalog.api.dto;

import java.time.LocalDate;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 Promotion. active = activeAt(목록) 또는 현재 시각(상세) 기준 진행 중 여부(KST, 데이터설계서 D-5). */
@Schema(name = "Promotion")
public record Promotion(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, example = "PR-2026-07") String id,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String name,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, allowableValues = { "percent", "amount" })
		@JsonProperty("discount_type") String discountType,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) @JsonProperty("discount_value") Integer discountValue,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) @JsonProperty("starts_on") LocalDate startsOn,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) @JsonProperty("ends_on") LocalDate endsOn,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, allowableValues = { "online", "store", "all" }) String channel,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, description = "중복 적용 가능 여부") Boolean stackable,
		String conditions,
		@JsonProperty("product_ids") List<String> productIds,
		@JsonProperty("category_ids") List<String> categoryIds,
		@Schema(description = "activeAt 기준 진행 중 여부") Boolean active) {
}
