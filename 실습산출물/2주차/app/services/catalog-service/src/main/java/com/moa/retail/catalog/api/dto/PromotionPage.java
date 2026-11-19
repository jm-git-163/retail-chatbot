package com.moa.retail.catalog.api.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 PromotionPage. */
@Schema(name = "PromotionPage")
public record PromotionPage(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) List<Promotion> items,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int page,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int size,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) long total) {
}
