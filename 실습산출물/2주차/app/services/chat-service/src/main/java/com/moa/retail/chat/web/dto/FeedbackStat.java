package com.moa.retail.chat.web.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.FeedbackStat */
@Schema(name = "FeedbackStat")
public record FeedbackStat(
		@JsonProperty("intent") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Intent intent,
		@JsonProperty("up") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) long up,
		@JsonProperty("down") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) long down,
		@JsonProperty("up_ratio") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) double upRatio) {
}
