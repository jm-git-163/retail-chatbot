package com.moa.retail.chat.web.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.Problem */
@Schema(name = "Problem")
@JsonInclude(JsonInclude.Include.NON_NULL)
public record Problem(
		@JsonProperty("code") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String code,
		@JsonProperty("message") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String message,
		@JsonProperty("request_id") String requestId) {
}
