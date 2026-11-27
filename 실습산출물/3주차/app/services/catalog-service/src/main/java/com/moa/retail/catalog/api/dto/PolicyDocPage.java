package com.moa.retail.catalog.api.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 PolicyDocPage. */
@Schema(name = "PolicyDocPage")
public record PolicyDocPage(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) List<PolicyDoc> items,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int page,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) int size,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) long total) {
}
