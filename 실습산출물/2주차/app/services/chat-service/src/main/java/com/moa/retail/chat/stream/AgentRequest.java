package com.moa.retail.chat.stream;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

/** agent.yaml components.schemas.AgentRequest — chat-service → agent-orchestrator 요청 본문. */
@JsonInclude(JsonInclude.Include.NON_NULL)
public record AgentRequest(@JsonProperty("conversation_id") String conversationId,
		@JsonProperty("message") String message, @JsonProperty("user_type") String userType,
		@JsonProperty("channel") String channel, @JsonProperty("tone") String tone,
		@JsonProperty("length") String length, @JsonProperty("pii_masked") boolean piiMasked,
		@JsonProperty("history") List<HistoryTurn> history) {

	/** agent.yaml HistoryTurn — 최근 턴(최대 6). product_ids·promotion_ids 는 그 턴 답변의 citation 에서 뽑는다. */
	@JsonInclude(JsonInclude.Include.NON_EMPTY)
	public record HistoryTurn(@JsonProperty("role") String role, @JsonProperty("content") String content,
			@JsonProperty("product_ids") List<String> productIds,
			@JsonProperty("promotion_ids") List<String> promotionIds) {
	}

}
