package com.moa.retail.catalog.api.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 Problem — 오류 응답. */
@Schema(name = "Problem")
public record Problem(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String code,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String message,
		@JsonProperty("request_id") String requestId) {
}
