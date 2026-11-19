package com.moa.retail.chat.web.dto;

import java.time.OffsetDateTime;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Conversation */
@Schema(name = "Conversation")
public record Conversation(
		@JsonProperty("id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@JsonProperty("title") @Schema(description = "Spring AI(chat-small) 요약 제목") String title,
		@JsonProperty("user_type") UserType userType,
		@JsonProperty("created_at") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) OffsetDateTime createdAt,
		@JsonProperty("updated_at") OffsetDateTime updatedAt) {
}
