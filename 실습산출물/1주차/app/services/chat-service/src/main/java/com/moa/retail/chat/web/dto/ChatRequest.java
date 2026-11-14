package com.moa.retail.chat.web.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/** chat.yaml components.schemas.ChatRequest */
@Schema(name = "ChatRequest")
public record ChatRequest(
		@JsonProperty("conversation_id") @Schema(nullable = true, description = "없으면 새 대화를 만든다") String conversationId,
		@JsonProperty("message") @NotNull @Size(min = 1, max = 2000) @Schema(requiredMode = Schema.RequiredMode.REQUIRED, minLength = 1, maxLength = 2000) String message,
		@JsonProperty("user_type") @NotNull @Schema(requiredMode = Schema.RequiredMode.REQUIRED) UserType userType,
		@JsonProperty("channel") @Pattern(regexp = "instagram|web_banner") @Schema(allowableValues = { "instagram", "web_banner" }, description = "S4 전용(마케터 모드)") String channel,
		@JsonProperty("tone") @Size(max = 50) @Schema(maxLength = 50, description = "S4 전용") String tone,
		@JsonProperty("length") @Pattern(regexp = "short|medium|long") @Schema(allowableValues = { "short", "medium", "long" }, description = "S4 전용 — 안 하나의 길이(SCR-03)") String length) {
}
