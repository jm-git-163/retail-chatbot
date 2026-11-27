package com.moa.retail.chat.web.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.FeedbackPage */
@Schema(name = "FeedbackPage")
public record FeedbackPage(
		@JsonProperty("items") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) List<FeedbackItem> items,
		@JsonProperty("page") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) int page,
		@JsonProperty("size") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) int size,
		@JsonProperty("total") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) long total) {
}
