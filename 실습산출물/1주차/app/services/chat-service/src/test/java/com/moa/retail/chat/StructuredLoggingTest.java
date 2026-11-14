package com.moa.retail.chat;

import java.util.List;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;

import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

import static org.assertj.core.api.Assertions.assertThat;

/** JSON 한 줄 로그에 requestId(MDC)·service·ts·level·msg 가 남는지, 개인정보 원문이 없는지. */
@ExtendWith(OutputCaptureExtension.class)
class StructuredLoggingTest extends IntegrationTestBase {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	@Test
	void 요청_로그는_JSON이고_requestId를_담는다(CapturedOutput output) throws Exception {
		SseClient.Result result = SseClient.stream(SseClient.post(this.port, "/api/chat/stream",
				"{\"message\":\"연락처 010-9876-5432 scenario:normal\",\"user_type\":\"customer\"}", "log-req-77")
			.build(), Integer.MAX_VALUE);
		assertThat(result.last().event()).isEqualTo("done");

		List<JsonNode> lines = output.getOut()
			.lines()
			.filter((l) -> l.startsWith("{") && l.contains("log-req-77"))
			.map(JSON::readTree)
			.toList();
		assertThat(lines).isNotEmpty();
		JsonNode start = lines.stream()
			.filter((n) -> n.path("msg").asString("").startsWith("스트림 시작"))
			.findFirst()
			.orElseThrow();
		assertThat(start.get("requestId").asString()).isEqualTo("log-req-77");
		assertThat(start.get("service").asString()).isEqualTo("chat-service");
		assertThat(start.get("level").asString()).isEqualTo("INFO");
		assertThat(start.has("ts")).isTrue();
		// 스트림 처리 스레드(reactor)에서 남긴 로그도 같은 requestId
		assertThat(lines).anyMatch((n) -> n.path("msg").asString("").startsWith("assistant 메시지 저장"));
		// 개인정보 원문은 로그에 없다
		assertThat(output.getOut()).doesNotContain("010-9876-5432");
	}

}
