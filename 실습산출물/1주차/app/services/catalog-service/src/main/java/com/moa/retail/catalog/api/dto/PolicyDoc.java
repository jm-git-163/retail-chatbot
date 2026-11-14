package com.moa.retail.catalog.api.dto;

import java.time.LocalDate;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 PolicyDoc — 메타만(본문은 retrieval-service). */
@Schema(name = "PolicyDoc")
public record PolicyDoc(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, example = "POL-RETURN") String id,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String title,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED, allowableValues = { "policy", "brand_guide" })
		@JsonProperty("doc_type") String docType,
		@JsonProperty("valid_from") LocalDate validFrom,
		String source) {
}
