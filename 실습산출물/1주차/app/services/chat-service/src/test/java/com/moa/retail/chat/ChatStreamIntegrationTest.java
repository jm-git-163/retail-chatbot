package com.moa.retail.chat;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.support.FakeOrchestrator;
import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;
import com.moa.retail.chat.support.SseClient.Frame;
import com.moa.retail.chat.support.SseClient.Result;

import static org.assertj.core.api.Assertions.assertThat;

/** POST /api/chat/stream 중계·저장·오류·마감·취소·요청 ID 전파. */
class ChatStreamIntegrationTest extends IntegrationTestBase {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	private Result stream(String message, String conversationId, String requestId) throws Exception {
		return SseClient.stream(SseClient.post(this.port, "/api/chat/stream", body(message, conversationId), requestId)
			.build(), Integer.MAX_VALUE);
	}

	private static String body(String message, String conversationId) {
		String conv = (conversationId != null) ? "\"" + conversationId + "\"" : "null";
		return "{\"conversation_id\":" + conv + ",\"message\":" + JSON.writeValueAsString(message)
				+ ",\"user_type\":\"customer\"}";
	}

	private static JsonNode data(Frame frame) {
		return JSON.readTree(frame.data());
	}

	@Test
	void 이벤트를_받는_즉시_순서대로_중계하고_done_뒤에_메시지와_근거를_저장한다() throws Exception {
		Result result = stream("여름 린넨 셔츠 추천해 줘", null, "it-req-normal-1");

		assertThat(result.status()).isEqualTo(200);
		assertThat(result.contentType()).startsWith("text/event-stream");
		assertThat(result.requestIdHeader()).isEqualTo("it-req-normal-1");
		assertThat(result.eventNames()).containsExactly("agent", "token", "token", "token", "token", "token",
				"citation", "citation", "done");
		// id 는 0부터 1씩 증가
		assertThat(result.frames().stream().map(Frame::id).toList()).containsExactly("0", "1", "2", "3", "4", "5", "6",
				"7", "8");
		// token seq 순서 유지
		assertThat(result.frames().stream().filter((f) -> "token".equals(f.event())).map((f) -> data(f).get("seq").asInt()))
			.containsExactly(0, 1, 2, 3, 4);

		// 순차 전달: 첫 이벤트 수신 시각 < orchestrator 마지막 송신 시각(버퍼링하면 실패)
		List<Long> sent = ORCHESTRATOR.sendTimesSnapshot();
		assertThat(sent).hasSize(9);
		assertThat(SseClient.deliveredIncrementally(result, sent)).isTrue();
		// 각 이벤트가 다음 이벤트 송신 전에 도착했는지(token 사이 250ms 간격)
		for (int i = 0; i < 5; i++) {
			assertThat(result.frames().get(i).receivedAt()).as("frame %d", i).isLessThan(sent.get(i + 1));
		}

		JsonNode done = data(result.last());
		assertThat(done.get("type").asString()).isEqualTo("done");
		assertThat(done.get("intent").asString()).isEqualTo("S1");
		assertThat(done.get("request_id").asString()).isEqualTo("it-req-normal-1");
		String conversationId = done.get("conversation_id").asString();
		String messageId = done.get("message_id").asString();
		assertThat(UUID.fromString(conversationId)).isNotNull();

		List<Map<String, Object>> rows = this.jdbc
			.sql("SELECT id::text AS id, role, content, intent, citations::text AS citations, needs_check, usage::text AS usage, request_id FROM chat.message WHERE conversation_id = ?::uuid ORDER BY seq")
			.param(conversationId)
			.query()
			.listOfRows();
		assertThat(rows).hasSize(2);
		assertThat(rows.get(0)).containsEntry("role", "user").containsEntry("content", "여름 린넨 셔츠 추천해 줘")
			.containsEntry("request_id", "it-req-normal-1");
		assertThat(rows.get(1)).containsEntry("role", "assistant").containsEntry("id", messageId)
			.containsEntry("content", "문장0. 문장1. 문장2. 문장3. 문장4. ")
			.containsEntry("intent", "S1")
			.containsEntry("needs_check", false);
		JsonNode citations = JSON.readTree((String) rows.get(1).get("citations"));
		assertThat(citations).hasSize(2);
		assertThat(citations.get(0).get("id").asString()).isEqualTo("P-1023");
		assertThat(citations.get(0).has("type")).as("type 필드는 저장하지 않는다").isFalse();
		assertThat(citations.get(0).get("card").get("price").asInt()).isEqualTo(45000);
		assertThat(citations.get(1).get("kind").asString()).isEqualTo("faq");
		assertThat(JSON.readTree((String) rows.get(1).get("usage")).get("model").asString()).isEqualTo("chat-large");

		// 요청 ID·본문 전파(agent.yaml AgentRequest)
		FakeOrchestrator.Recorded req = ORCHESTRATOR.lastRequest();
		assertThat(req.requestId()).isEqualTo("it-req-normal-1");
		assertThat(req.body().get("conversation_id").asString()).isEqualTo(conversationId);
		assertThat(req.body().get("user_type").asString()).isEqualTo("customer");
		assertThat(req.body().get("pii_masked").asBoolean()).isFalse();
		assertThat(req.body().has("history")).isTrue();
		assertThat(req.body().get("history")).isEmpty();
	}

	@Test
	void 같은_대화의_다음_질문에는_최근_턴과_상품_ID를_넘긴다() throws Exception {
		Result first = stream("린넨 셔츠 추천", null, "it-req-turn-1");
		String conversationId = data(first.last()).get("conversation_id").asString();

		Result second = stream("이 셔츠 할인 있어?", conversationId, "it-req-turn-2");
		assertThat(second.last().event()).isEqualTo("done");
		assertThat(data(second.last()).get("conversation_id").asString()).isEqualTo(conversationId);

		JsonNode history = ORCHESTRATOR.lastRequest().body().get("history");
		assertThat(history).hasSize(2);
		assertThat(history.get(0).get("role").asString()).isEqualTo("user");
		assertThat(history.get(1).get("role").asString()).isEqualTo("assistant");
		assertThat(history.get(1).get("product_ids").get(0).asString()).isEqualTo("P-1023");
		Long count = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE conversation_id = ?::uuid")
			.param(conversationId)
			.query(Long.class)
			.single();
		assertThat(count).isEqualTo(4L);
	}

	@Test
	void 요청_ID가_없으면_만들어서_응답과_하위_요청에_같은_값을_쓴다() throws Exception {
		Result result = stream("셔츠 추천", null, null);
		assertThat(result.requestIdHeader()).isNotBlank();
		assertThat(ORCHESTRATOR.lastRequest().requestId()).isEqualTo(result.requestIdHeader());
		assertThat(data(result.last()).get("request_id").asString()).isEqualTo(result.requestIdHeader());
	}

	@Test
	void 개인정보는_마스킹해서_저장하고_전달한다() throws Exception {
		Result result = stream("제 번호 010-1234-5678 로 연락 주세요 scenario:normal", null, "it-req-pii");
		String conversationId = data(result.last()).get("conversation_id").asString();
		String stored = this.jdbc
			.sql("SELECT content FROM chat.message WHERE conversation_id = ?::uuid AND role = 'user'")
			.param(conversationId)
			.query(String.class)
			.single();
		assertThat(stored).doesNotContain("010-1234-5678").contains("[전화번호]");
		Boolean piiMasked = this.jdbc
			.sql("SELECT pii_masked FROM chat.message WHERE conversation_id = ?::uuid AND role = 'user'")
			.param(conversationId)
			.query(Boolean.class)
			.single();
		assertThat(piiMasked).isTrue();
		JsonNode body = ORCHESTRATOR.lastRequest().body();
		assertThat(body.get("message").asString()).doesNotContain("010-1234-5678");
		assertThat(body.get("pii_masked").asBoolean()).isTrue();
	}

	@Test
	void reset_뒤에는_지운_내용을_빼고_저장한다() throws Exception {
		Result result = stream("셔츠 추천 scenario:reset", null, "it-req-reset");
		assertThat(result.eventNames()).contains("reset");
		String messageId = data(result.last()).get("message_id").asString();
		String content = this.jdbc.sql("SELECT content FROM chat.message WHERE id = ?::uuid")
			.param(messageId)
			.query(String.class)
			.single();
		assertThat(content).isEqualTo("다시 쓴 답변.");
	}

	@Test
	void 하위_error_이벤트는_그대로_중계하고_assistant_메시지는_저장하지_않는다() throws Exception {
		Result result = stream("셔츠 scenario:error", null, "it-req-error");
		assertThat(result.eventNames()).containsExactly("agent", "token", "error");
		JsonNode error = data(result.last());
		assertThat(error.get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertThat(error.get("retryable").asBoolean()).isTrue();
		assertThat(error.get("request_id").asString()).isEqualTo("from-orchestrator");
		Long assistants = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE role = 'assistant'")
			.query(Long.class)
			.single();
		Long users = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE role = 'user'").query(Long.class).single();
		assertThat(assistants).isZero();
		assertThat(users).isEqualTo(1L);
	}

	@Test
	void done_없이_끊기면_LLM_STREAM_INTERRUPTED() throws Exception {
		Result result = stream("셔츠 scenario:eof", null, "it-req-eof");
		assertThat(result.eventNames()).containsExactly("agent", "token", "error");
		JsonNode error = data(result.last());
		assertThat(error.get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertThat(error.get("request_id").asString()).isEqualTo("it-req-eof");
	}

	@Test
	void 하위가_5xx면_error_INTERNAL_4xx면_BAD_REQUEST() throws Exception {
		Result r503 = stream("셔츠 scenario:http503", null, "it-req-503");
		assertThat(r503.status()).isEqualTo(200);
		assertThat(r503.eventNames()).containsExactly("error");
		JsonNode e503 = data(r503.last());
		assertThat(e503.get("type").asString()).isEqualTo("error");
		assertThat(e503.get("code").asString()).isEqualTo("INTERNAL");
		assertThat(e503.get("retryable").asBoolean()).isTrue();
		assertThat(e503.get("request_id").asString()).isEqualTo("it-req-503");

		Result r400 = stream("셔츠 scenario:http400", null, "it-req-400");
		JsonNode e400 = data(r400.last());
		assertThat(e400.get("code").asString()).isEqualTo("BAD_REQUEST");
		assertThat(e400.get("retryable").asBoolean()).isFalse();
	}

	@Test
	void 종단_마감을_넘기면_UPSTREAM_TIMEOUT을_보내고_하위_연결을_끊는다() throws Exception {
		Result result = stream("셔츠 scenario:stall", null, "it-req-timeout");
		long elapsedMs = TimeUnit.NANOSECONDS.toMillis(result.finishedAt() - result.startedAt());

		assertThat(result.eventNames()).containsExactly("agent", "error");
		JsonNode error = data(result.last());
		assertThat(error.get("type").asString()).isEqualTo("error");
		assertThat(error.get("code").asString()).isEqualTo("UPSTREAM_TIMEOUT");
		assertThat(error.get("retryable").asBoolean()).isTrue();
		assertThat(error.get("request_id").asString()).isEqualTo("it-req-timeout");
		// 마감 2초(테스트 설정) — 가짜 orchestrator 는 6초를 버티므로 마감이 없으면 6초 이상 걸린다
		assertThat(elapsedMs).isBetween(1800L, 4500L);
		// 하트비트(0.7초) 주석 줄
		assertThat(result.comments()).contains("ping");
		// 하위 연결 취소 전파
		assertThat(ORCHESTRATOR.disconnected.await(5, TimeUnit.SECONDS)).isTrue();
		Long assistants = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE role = 'assistant'")
			.query(Long.class)
			.single();
		assertThat(assistants).isZero();
	}

	@Test
	void 클라이언트가_끊으면_하위_스트림도_취소한다() throws Exception {
		Result result = SseClient.stream(
				SseClient.post(this.port, "/api/chat/stream", body("셔츠 scenario:long", null), "it-req-cancel").build(),
				2);
		assertThat(result.frames()).hasSize(2);
		// 가짜 orchestrator 는 10초 동안 token 을 보내려 한다. 취소가 전파되면 그 전에 쓰기 실패가 난다.
		assertThat(ORCHESTRATOR.disconnected.await(6, TimeUnit.SECONDS)).isTrue();
	}

	@Test
	void 순차_단언은_버퍼링된_전달을_잡아낸다() throws Exception {
		// 음성 검증: 가짜 orchestrator 가 이벤트를 모았다가 한꺼번에 보내면(경로 어딘가의 버퍼링과 같다) 같은 판정이 false 가 된다.
		Result result = stream("셔츠 scenario:buffered", null, "it-req-buffered");
		assertThat(result.eventNames()).endsWith("done");
		assertThat(SseClient.deliveredIncrementally(result, ORCHESTRATOR.sendTimesSnapshot())).isFalse();
	}

}
