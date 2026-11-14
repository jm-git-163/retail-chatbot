package com.moa.retail.chat.web.dto;

import java.time.OffsetDateTime;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/**
 * chat.yaml components.schemas.FeedbackItem (계약은 allOf[Feedback, 추가 필드]).
 * 필드 집합·필수 항목은 같고, springdoc 출력은 allOf 대신 평탄화된 객체다.
 */
@Schema(name = "FeedbackItem")
public record FeedbackItem(
		@JsonProperty("id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@JsonProperty("message_id") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String messageId,
		@JsonProperty("rating") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) Rating rating,
		@JsonProperty("created_at") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) OffsetDateTime createdAt,
		@JsonProperty("conversation_id") String conversationId,
		@JsonProperty("intent") Intent intent,
		@JsonProperty("message_excerpt") @Schema(description = "답변 앞부분(마스킹된 값)") String messageExcerpt) {
}
