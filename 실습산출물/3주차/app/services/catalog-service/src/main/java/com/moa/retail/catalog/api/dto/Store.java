package com.moa.retail.catalog.api.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 Store. product_ids = 취급 상품(재고 아님). */
@Schema(name = "Store")
public record Store(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String name,
		String region,
		@Schema(description = "취급 상품(그래프 STOCKS 관계의 원본)") @JsonProperty("product_ids") List<String> productIds) {
}
