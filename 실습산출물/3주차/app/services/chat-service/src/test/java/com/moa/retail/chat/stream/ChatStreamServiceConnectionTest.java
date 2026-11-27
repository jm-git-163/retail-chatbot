package com.moa.retail.chat.stream;

import java.net.ServerSocket;
import java.time.Duration;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.config.AppConfig;
import com.moa.retail.chat.config.ChatProperties;
import com.moa.retail.chat.service.ChatHistoryService;

import org.springframework.http.codec.ServerSentEvent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

/** 하위(orchestrator) 연결 자체가 안 될 때 계약 error 이벤트 하나로 끝나는지 — 실제 WebClient 로 닫힌 포트에 연결한다. */
class ChatStreamServiceConnectionTest {

	private final JsonMapper json = JsonMapper.builder().build();

	@Test
	void 연결_거부면_error_INTERNAL_하나로_끝난다() throws Exception {
		int closedPort;
		try (ServerSocket socket = new ServerSocket(0)) {
			closedPort = socket.getLocalPort();
		}
		ChatProperties properties = new ChatProperties("http://127.0.0.1:" + closedPort,
				new ChatProperties.Stream(Duration.ofSeconds(5), Duration.ofSeconds(15), Duration.ofSeconds(2), 6),
				new ChatProperties.Title("chat-small", Duration.ofSeconds(1), 30));
		ChatHistoryService history = mock(ChatHistoryService.class);
		AgentClient client = new AgentClient(new AppConfig().agentWebClient(properties), this.json);
		ChatStreamService service = new ChatStreamService(client, history, this.json, properties);

		AgentRequest request = new AgentRequest(UUID.randomUUID().toString(), "질문", "customer", null, null, null,
				false, List.of());
		long started = System.nanoTime();
		List<ServerSentEvent<String>> events = service.relay(UUID.randomUUID(), request, "unit-req-refused")
			.collectList()
			.block(Duration.ofSeconds(10));
		long elapsedMs = (System.nanoTime() - started) / 1_000_000;

		assertThat(events).hasSize(1);
		assertThat(events.get(0).event()).isEqualTo("error");
		assertThat(events.get(0).id()).isEqualTo("0");
		JsonNode data = this.json.readTree(events.get(0).data());
		assertThat(data.get("type").asString()).isEqualTo("error");
		assertThat(data.get("code").asString()).isEqualTo("INTERNAL");
		assertThat(data.get("retryable").asBoolean()).isTrue();
		assertThat(data.get("request_id").asString()).isEqualTo("unit-req-refused");
		assertThat(data.get("message").asString()).isNotBlank();
		// 마감(5초)까지 기다리지 않고 바로 끝난다
		assertThat(elapsedMs).isLessThan(4000L);
		verify(history, never()).saveAssistant(any(), any(), any(), any(), any(), org.mockito.ArgumentMatchers.anyBoolean(),
				any(), any());
	}

	@Test
	void 종단_마감은_하위가_응답하지_않을_때도_동작한다() throws Exception {
		// 연결은 받지만 응답하지 않는 서버(accept 만 하는 소켓) — 응답 헤더조차 오지 않는 경우
		try (ServerSocket silent = new ServerSocket(0)) {
			ChatProperties properties = new ChatProperties("http://127.0.0.1:" + silent.getLocalPort(),
					new ChatProperties.Stream(Duration.ofMillis(800), Duration.ofSeconds(15), Duration.ofSeconds(2), 6),
					new ChatProperties.Title("chat-small", Duration.ofSeconds(1), 30));
			ChatStreamService service = new ChatStreamService(
					new AgentClient(new AppConfig().agentWebClient(properties), this.json),
					mock(ChatHistoryService.class), this.json, properties);
			List<ServerSentEvent<String>> events = service
				.relay(UUID.randomUUID(), new AgentRequest("c", "q", "customer", null, null, null, false, List.of()),
						"unit-req-silent")
				.collectList()
				.block(Duration.ofSeconds(5));
			assertThat(events).hasSize(1);
			assertThat(this.json.readTree(events.get(0).data()).get("code").asString()).isEqualTo("UPSTREAM_TIMEOUT");
		}
	}

}
