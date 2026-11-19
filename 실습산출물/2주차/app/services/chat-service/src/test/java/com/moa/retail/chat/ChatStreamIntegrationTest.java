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
import com.moa.retail.chat.support.StreamEventContract;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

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

	/** 받은 모든 SSE 이벤트가 chat.yaml StreamEvent 스키마를 지키는지(계약 파일이 있을 때). */
	private static void assertStreamContract(Result result) {
		if (!StreamEventContract.available()) {
			return;
		}
		for (Frame frame : result.frames()) {
			assertThat(StreamEventContract.violations(frame.event(), frame.data())).as("event %s: %s", frame.event(),
					frame.data())
				.isEmpty();
		}
	}

	private List<Map<String, Object>> assistantRows() {
		return this.jdbc
			.sql("SELECT content, intent, needs_check, citations::text AS citations FROM chat.message WHERE role = 'assistant' ORDER BY seq")
			.query()
			.listOfRows();
	}

	@Test
	void 이벤트를_받는_즉시_순서대로_중계하고_done_뒤에_메시지와_근거를_저장한다() throws Exception {
		Result result = stream("여름 린넨 셔츠 추천해 줘", null, "it-req-normal-1");

		assertThat(result.status()).isEqualTo(200);
		assertThat(result.contentType()).startsWith("text/event-stream");
		assertThat(result.requestIdHeader()).isEqualTo("it-req-normal-1");
		assertStreamContract(result);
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
		assertStreamContract(result);
		String messageId = data(result.last()).get("message_id").asString();
		String content = this.jdbc.sql("SELECT content FROM chat.message WHERE id = ?::uuid")
			.param(messageId)
			.query(String.class)
			.single();
		assertThat(content).isEqualTo("다시 쓴 답변.");
	}

	@Test
	void 하위_error_이벤트는_그대로_중계하고_intent를_알면_부분_답변을_needs_check로_저장한다() throws Exception {
		Result result = stream("셔츠 scenario:error", null, "it-req-error");
		assertThat(result.eventNames()).containsExactly("agent", "token", "error");
		assertStreamContract(result);
		JsonNode error = data(result.last());
		assertThat(error.get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertThat(error.get("retryable").asBoolean()).isTrue();
		assertThat(error.get("request_id").asString()).isEqualTo("from-orchestrator");
		List<Map<String, Object>> assistants = assistantRows();
		assertThat(assistants).hasSize(1);
		assertThat(assistants.get(0)).containsEntry("content", "첫 문장입니다. ")
			.containsEntry("intent", "S1")
			.containsEntry("needs_check", true);
	}

	@Test
	void done_없이_끊기면_LLM_STREAM_INTERRUPTED() throws Exception {
		Result result = stream("셔츠 scenario:eof", null, "it-req-eof");
		assertThat(result.eventNames()).containsExactly("agent", "token", "error");
		JsonNode error = data(result.last());
		assertThat(error.get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertThat(error.get("request_id").asString()).isEqualTo("it-req-eof");
		assertStreamContract(result);
		// router 를 지나 intent(S1)를 알므로 부분 답변 저장
		assertThat(assistantRows()).singleElement()
			.satisfies((row) -> assertThat(row).containsEntry("content", "끊기기 전 문장. ")
				.containsEntry("needs_check", true)
				.containsEntry("intent", "S1"));
	}

	@Test
	void intent를_모르는_상태의_오류는_저장하지_않고_다음_턴_history에서_짝_없는_질문을_뺀다() throws Exception {
		Result first = stream("린넨 셔츠 추천", null, "it-req-ni-1");
		String conversationId = data(first.last()).get("conversation_id").asString();

		Result broken = stream("이 셔츠 할인 있어? scenario:nointent", conversationId, "it-req-ni-2");
		assertThat(broken.eventNames()).containsExactly("agent", "error");
		assertThat(data(broken.last()).get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertStreamContract(broken);
		assertThat(assistantRows()).hasSize(1); // 첫 턴의 답변만

		Result retry = stream("이 셔츠 할인 있어? scenario:http503", conversationId, "it-req-ni-3");
		assertThat(data(retry.last()).get("code").asString()).isEqualTo("INTERNAL");
		assertThat(assistantRows()).hasSize(1);

		Result ok = stream("이 셔츠 할인 있어?", conversationId, "it-req-ni-4");
		assertThat(ok.last().event()).isEqualTo("done");
		JsonNode history = ORCHESTRATOR.lastRequest().body().get("history");
		// 짝 없는 user 2건(오류 턴)은 빠지고 첫 턴의 user·assistant 만 남는다
		assertThat(history).hasSize(2);
		assertThat(history.get(0).get("role").asString()).isEqualTo("user");
		assertThat(history.get(0).get("content").asString()).isEqualTo("린넨 셔츠 추천");
		assertThat(history.get(1).get("role").asString()).isEqualTo("assistant");
		for (int i = 1; i < history.size(); i++) {
			assertThat(history.get(i - 1).get("role").asString() + history.get(i).get("role").asString())
				.as("user 턴이 연속으로 들어가면 안 된다")
				.isNotEqualTo("useruser");
		}
	}

	@Test
	void 부분_답변으로_저장된_턴은_history에_짝으로_들어간다() throws Exception {
		Result first = stream("셔츠 scenario:error", null, "it-req-ph-1");
		assertThat(first.last().event()).isEqualTo("error");
		String conversationId = this.jdbc.sql("SELECT conversation_id::text FROM chat.message LIMIT 1")
			.query(String.class)
			.single();
		stream("다음 질문", conversationId, "it-req-ph-2");
		JsonNode history = ORCHESTRATOR.lastRequest().body().get("history");
		assertThat(history).hasSize(2);
		assertThat(history.get(1).get("role").asString()).isEqualTo("assistant");
		assertThat(history.get(1).get("content").asString()).isEqualTo("첫 문장입니다. ");
	}

	@Test
	void 하위_HTTP_오류는_5xx_4xx_429_모두_error_INTERNAL_재시도_가능() throws Exception {
		Result r503 = stream("셔츠 scenario:http503", null, "it-req-503");
		assertThat(r503.status()).isEqualTo(200);
		assertThat(r503.eventNames()).containsExactly("error");
		JsonNode e503 = data(r503.last());
		assertThat(e503.get("type").asString()).isEqualTo("error");
		assertThat(e503.get("code").asString()).isEqualTo("INTERNAL");
		assertThat(e503.get("retryable").asBoolean()).isTrue();
		assertThat(e503.get("request_id").asString()).isEqualTo("it-req-503");

		assertStreamContract(r503);

		// chat-service 가 이미 같은 제약으로 검증한 요청이라 하위 4xx 는 내부 계약 불일치 → INTERNAL(재시도 가능)
		Result r400 = stream("셔츠 scenario:http400", null, "it-req-400");
		JsonNode e400 = data(r400.last());
		assertThat(e400.get("code").asString()).isEqualTo("INTERNAL");
		assertThat(e400.get("retryable").asBoolean()).isTrue();

		Result r429 = stream("셔츠 scenario:http429", null, "it-req-429");
		JsonNode e429 = data(r429.last());
		assertThat(e429.get("code").asString()).isEqualTo("INTERNAL");
		assertThat(e429.get("retryable").asBoolean()).isTrue();
		assertStreamContract(r429);
		// 이벤트를 하나도 받지 못했으므로(intent 모름) assistant 저장 없음
		assertThat(assistantRows()).isEmpty();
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
		assertStreamContract(result);
		// intent 는 알지만 받은 token 이 없다 → 빈 답변은 저장하지 않는다
		assertThat(assistantRows()).isEmpty();
		assertUnansweredTurnExcludedFromNextHistory("셔츠 scenario:stall");
	}

	/** 방금 끝난(답변 없는) 턴의 user 메시지가 같은 대화의 다음 턴 history 에서 빠지는지. */
	private void assertUnansweredTurnExcludedFromNextHistory(String unansweredMessage) throws Exception {
		String conversationId = this.jdbc.sql("SELECT conversation_id::text FROM chat.message LIMIT 1")
			.query(String.class)
			.single();
		Result next = stream("다음 질문", conversationId, "it-req-next");
		assertThat(next.last().event()).isEqualTo("done");
		JsonNode history = ORCHESTRATOR.lastRequest().body().get("history");
		assertThat(history).as("답변 없는 user 턴은 history 에서 빠진다").isEmpty();
		Long unanswered = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE role = 'user' AND content = ?")
			.param(unansweredMessage)
			.query(Long.class)
			.single();
		assertThat(unanswered).as("user 메시지 자체는 저장돼 있다").isEqualTo(1L);
	}

	@Test
	void token_0개에서_하위가_LLM_STREAM_INTERRUPTED로_끝내면_빈_답변을_저장하지_않는다() throws Exception {
		Result result = stream("셔츠 scenario:error0", null, "it-req-error0");
		assertThat(result.eventNames()).containsExactly("agent", "error");
		assertThat(data(result.last()).get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertStreamContract(result);
		assertThat(assistantRows()).isEmpty();
		assertUnansweredTurnExcludedFromNextHistory("셔츠 scenario:error0");
	}

	@Test
	void token_0개에서_연결이_끊겨_chat이_LLM_STREAM_INTERRUPTED로_판정해도_빈_답변을_저장하지_않는다() throws Exception {
		Result result = stream("셔츠 scenario:eof0", null, "it-req-eof0");
		assertThat(result.eventNames()).containsExactly("agent", "error");
		JsonNode error = data(result.last());
		assertThat(error.get("code").asString()).isEqualTo("LLM_STREAM_INTERRUPTED");
		assertThat(error.get("request_id").asString()).isEqualTo("it-req-eof0");
		assertStreamContract(result);
		assertThat(assistantRows()).isEmpty();
		assertUnansweredTurnExcludedFromNextHistory("셔츠 scenario:eof0");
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
	void SSE_계약_검증기는_스키마_위반을_잡아낸다() {
		assumeTrue(StreamEventContract.available(), "chat.yaml 없음");
		// 양성: 계약 예시와 같은 형태
		assertThat(StreamEventContract.violations("done", "{\"type\":\"done\",\"intent\":\"S1\",\"citations\":[\"P-1\"],\"needs_check\":false,\"request_id\":\"r\",\"conversation_id\":\"c\",\"message_id\":\"m\",\"usage\":{\"model\":\"chat-large\",\"prompt_tokens\":1,\"completion_tokens\":2}}")).isEmpty();
		assertThat(StreamEventContract.violations("citation", "{\"type\":\"citation\",\"id\":\"F-1\",\"kind\":\"faq\",\"title\":\"t\"}")).isEmpty();
		// 음성: enum 밖 코드, 필수 누락, 계약에 없는 필드, 최소값 위반, 중첩 필드 타입, type 불일치, 모르는 이벤트
		assertThat(StreamEventContract.violations("error", "{\"type\":\"error\",\"code\":\"TIMEOUT\",\"message\":\"m\",\"retryable\":true,\"request_id\":\"r\"}")).isNotEmpty();
		assertThat(StreamEventContract.violations("error", "{\"type\":\"error\",\"code\":\"INTERNAL\",\"message\":\"m\",\"request_id\":\"r\"}")).isNotEmpty();
		assertThat(StreamEventContract.violations("done", "{\"type\":\"done\",\"intent\":\"S1\",\"citations\":[],\"needs_check\":false,\"request_id\":\"r\",\"foo\":1}")).anyMatch((v) -> v.contains("foo"));
		assertThat(StreamEventContract.violations("token", "{\"type\":\"token\",\"seq\":-1,\"text\":\"a\"}")).isNotEmpty();
		assertThat(StreamEventContract.violations("citation", "{\"type\":\"citation\",\"id\":\"P-1\",\"kind\":\"product\",\"title\":\"t\",\"card\":{\"name\":\"n\",\"price\":\"45000\"}}")).isNotEmpty();
		assertThat(StreamEventContract.violations("done", "{\"type\":\"error\",\"intent\":\"S1\",\"citations\":[],\"needs_check\":false,\"request_id\":\"r\"}")).isNotEmpty();
		assertThat(StreamEventContract.violations("message", "{}")).isNotEmpty();
	}

	@Test
	void 순차_단언은_버퍼링된_전달을_잡아낸다() throws Exception {
		// 음성 검증: 가짜 orchestrator 가 이벤트를 모았다가 한꺼번에 보내면(경로 어딘가의 버퍼링과 같다) 같은 판정이 false 가 된다.
		Result result = stream("셔츠 scenario:buffered", null, "it-req-buffered");
		assertThat(result.eventNames()).endsWith("done");
		assertThat(SseClient.deliveredIncrementally(result, ORCHESTRATOR.sendTimesSnapshot())).isFalse();
	}

}
