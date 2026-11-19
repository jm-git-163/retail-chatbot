package com.moa.retail.chat.stream;

import reactor.core.publisher.Flux;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.config.RequestIdFilter;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;

/** agent-orchestrator `POST /agent/stream`(agent.yaml) SSE 클라이언트. */
@Component
public class AgentClient {

	private static final ParameterizedTypeReference<ServerSentEvent<String>> SSE = new ParameterizedTypeReference<>() {
	};

	private final WebClient webClient;

	private final JsonMapper jsonMapper;

	public AgentClient(@Qualifier("agentWebClient") WebClient webClient, JsonMapper jsonMapper) {
		this.webClient = webClient;
		this.jsonMapper = jsonMapper;
	}

	/**
	 * 이벤트를 받는 대로 내보낸다(버퍼링 없음). 구독을 취소하면 하위 HTTP 연결도 닫힌다.
	 * 4xx·5xx 응답은 WebClientResponseException 으로 끝난다.
	 */
	public Flux<ServerSentEvent<String>> stream(AgentRequest request, String requestId) {
		String body = this.jsonMapper.writeValueAsString(request);
		return this.webClient.post()
			.uri("/agent/stream")
			.contentType(MediaType.APPLICATION_JSON)
			.accept(MediaType.TEXT_EVENT_STREAM)
			.header(RequestIdFilter.HEADER, requestId)
			.bodyValue(body)
			.retrieve()
			.bodyToFlux(SSE);
	}

}
