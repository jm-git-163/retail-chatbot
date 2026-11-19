package com.moa.retail.chat.web.dto;

import java.time.OffsetDateTime;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Message */
@Schema(name = "Message")
public record Message(
		@JsonProperty("id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@JsonProperty("role") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Role role,
		@JsonProperty("content") @Schema(requiredMode = Schema.RequiredMode.REQUIRED, description = "개인정보는 마스킹된 값(AC-FR17-2)") String content,
		@JsonProperty("intent") @JsonInclude(JsonInclude.Include.NON_NULL) Intent intent,
		@JsonProperty("citations") List<Citation> citations,
		@JsonProperty("rating") @Schema(nullable = true, description = "assistant 메시지에 남은 피드백(SCR-04)") Rating rating,
		@JsonProperty("created_at") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) OffsetDateTime createdAt) {
}
