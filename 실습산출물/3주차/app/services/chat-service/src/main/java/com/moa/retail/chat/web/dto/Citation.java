package com.moa.retail.chat.web.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.ArraySchema;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Citation (kind 에 faq 포함 — 계약 변경 반영). */
@Schema(name = "Citation")
@JsonInclude(JsonInclude.Include.NON_NULL)
@JsonIgnoreProperties(ignoreUnknown = true)
public record Citation(
		@JsonProperty("id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED, description = "데이터 저장소에 존재하는 ID") String id,
		@JsonProperty("kind") @Schema(requiredMode = Schema.RequiredMode.REQUIRED, allowableValues = { "product", "promotion", "policy", "faq", "brand_guide", "graph" }) String kind,
		@JsonProperty("title") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String title,
		@JsonProperty("source") @Schema(description = "문서명·조항 번호 등") String source,
		@JsonProperty("snippet") String snippet,
		@JsonProperty("card") ProductCard card,
		@JsonProperty("path") @ArraySchema(schema = @Schema(implementation = String.class), arraySchema = @Schema(description = "그래프 근거 경로(kind=graph)")) List<String> path) {
}
