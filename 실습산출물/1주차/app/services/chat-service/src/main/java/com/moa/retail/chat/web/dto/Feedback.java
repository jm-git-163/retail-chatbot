package com.moa.retail.chat.web.dto;

import java.time.OffsetDateTime;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Feedback */
@Schema(name = "Feedback")
public record Feedback(
		@JsonProperty("id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@JsonProperty("message_id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String messageId,
		@JsonProperty("rating") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Rating rating,
		@JsonProperty("created_at") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) OffsetDateTime createdAt) {
}
