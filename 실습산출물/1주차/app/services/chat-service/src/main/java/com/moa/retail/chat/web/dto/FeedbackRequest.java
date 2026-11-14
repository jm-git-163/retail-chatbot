package com.moa.retail.chat.web.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/** chat.yaml components.schemas.FeedbackRequest */
@Schema(name = "FeedbackRequest")
public record FeedbackRequest(
		@JsonProperty("message_id") @NotBlank @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String messageId,
		@JsonProperty("rating") @NotNull @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Rating rating) {
}
