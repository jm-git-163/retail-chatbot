package com.moa.retail.catalog.api.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 StorePage. */
@Schema(name = "StorePage")
public record StorePage(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) List<Store> items,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int page,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int size,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) long total) {
}
