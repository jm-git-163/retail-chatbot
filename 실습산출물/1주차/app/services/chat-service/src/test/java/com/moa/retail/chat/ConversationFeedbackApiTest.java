package com.moa.retail.chat;

import java.net.URI;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.health.actuate.endpoint.HealthEndpointGroup;
import org.springframework.boot.health.actuate.endpoint.HealthEndpointGroups;

import static org.assertj.core.api.Assertions.assertThat;

/** 대화 목록·메시지·피드백·통계 API — chat.yaml 필드·상태 코드·Problem 형식. */
class ConversationFeedbackApiTest extends IntegrationTestBase {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	@Autowired
	HealthEndpointGroups healthGroups;

	private UUID convOld;

	private UUID convNew;

	private UUID userMsg;

	private UUID s1Answer;

	private UUID s3Answer;

	@BeforeEach
	void seed() {
		this.convOld = insertConversation("오래된 대화", "customer", "2026-11-10T09:00:00+09:00");
		this.convNew = insertConversation(null, "marketer", "2026-11-12T09:00:00+09:00");
		this.userMsg = insertMessage(this.convOld, "user", "린넨 셔츠 추천", null, "[]");
		this.s1Answer = insertMessage(this.convOld, "assistant", "린넨 레귤러 셔츠를 추천합니다.", "S1",
				"[{\"id\":\"P-1023\",\"kind\":\"product\",\"title\":\"린넨 레귤러 셔츠\",\"card\":{\"name\":\"린넨 레귤러 셔츠\",\"price\":45000,\"material\":\"린넨 100%\"}}]");
		insertMessage(this.convNew, "user", "반품 돼?", null, "[]");
		this.s3Answer = insertMessage(this.convNew, "assistant", "온라인 구매 상품은 매장 반품이 가능합니다.", "S3",
				"[{\"id\":\"POL-02\",\"kind\":\"policy\",\"title\":\"반품 정책\",\"source\":\"반품 정책 제3조\"}]");
	}

	private UUID insertConversation(String title, String userType, String updatedAt) {
		return this.jdbc
			.sql("INSERT INTO chat.conversation (title, user_type, created_at, updated_at) VALUES (?, ?, ?::timestamptz, ?::timestamptz) RETURNING id")
			.params(title, userType, updatedAt, updatedAt)
			.query(UUID.class)
			.single();
	}

	private UUID insertMessage(UUID conversationId, String role, String content, String intent, String citations) {
		return this.jdbc
			.sql("INSERT INTO chat.message (conversation_id, role, content, intent, citations) VALUES (?, ?, ?, ?, ?::jsonb) RETURNING id")
			.params(conversationId, role, content, intent, citations)
			.query(UUID.class)
			.single();
	}

	private HttpResponse<String> get(String path) throws Exception {
		return SseClient.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + this.port + path))
			.header("X-Request-Id", "api-req-1")
			.timeout(Duration.ofSeconds(10))
			.GET()
			.build());
	}

	private HttpResponse<String> postJson(String path, String json) throws Exception {
		return SseClient.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + this.port + path))
			.header("X-Request-Id", "api-req-2")
			.header("Content-Type", "application/json")
			.timeout(Duration.ofSeconds(10))
			.POST(HttpRequest.BodyPublishers.ofString(json))
			.build());
	}

	private static void assertProblem(HttpResponse<String> response, int status, String code) {
		assertThat(response.statusCode()).isEqualTo(status);
		assertThat(response.headers().firstValue("Content-Type").orElse("")).startsWith("application/json");
		JsonNode body = JSON.readTree(response.body());
		assertThat(body.get("code").asString()).isEqualTo(code);
		assertThat(body.get("message").asString()).isNotBlank();
		assertThat(body.get("request_id").asString()).isNotBlank();
	}

	@Test
	void 대화_목록은_최근순_페이지() throws Exception {
		HttpResponse<String> response = get("/api/chat/conversations?page=0&size=1");
		assertThat(response.statusCode()).isEqualTo(200);
		JsonNode body = JSON.readTree(response.body());
		assertThat(body.get("page").asInt()).isZero();
		assertThat(body.get("size").asInt()).isEqualTo(1);
		assertThat(body.get("total").asInt()).isEqualTo(2);
		assertThat(body.get("items")).hasSize(1);
		JsonNode first = body.get("items").get(0);
		assertThat(first.get("id").asString()).isEqualTo(this.convNew.toString());
		assertThat(first.get("user_type").asString()).isEqualTo("marketer");
		assertThat(first.has("created_at")).isTrue();
		assertThat(first.has("updated_at")).isTrue();

		JsonNode defaults = JSON.readTree(get("/api/chat/conversations").body());
		assertThat(defaults.get("size").asInt()).isEqualTo(20);
		assertThat(defaults.get("items").get(1).get("title").asString()).isEqualTo("오래된 대화");
	}

	@Test
	void 대화_목록_페이지_파라미터_검증은_400_Problem() throws Exception {
		assertProblem(get("/api/chat/conversations?page=-1"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/conversations?size=0"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/conversations?size=101"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/conversations?page=abc"), 400, "BAD_REQUEST");
		assertThat(JSON.readTree(get("/api/chat/conversations?size=100").body()).get("size").asInt()).isEqualTo(100);
	}

	@Test
	void 메시지는_시간순이고_근거와_평가를_포함한다() throws Exception {
		postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"up\"}");
		HttpResponse<String> response = get("/api/chat/conversations/" + this.convOld + "/messages");
		assertThat(response.statusCode()).isEqualTo(200);
		JsonNode list = JSON.readTree(response.body());
		assertThat(list).hasSize(2);
		JsonNode user = list.get(0);
		assertThat(user.get("id").asString()).isEqualTo(this.userMsg.toString());
		assertThat(user.get("role").asString()).isEqualTo("user");
		assertThat(user.has("intent")).isFalse();
		assertThat(user.get("rating").isNull()).isTrue();
		JsonNode answer = list.get(1);
		assertThat(answer.get("role").asString()).isEqualTo("assistant");
		assertThat(answer.get("intent").asString()).isEqualTo("S1");
		assertThat(answer.get("rating").asString()).isEqualTo("up");
		assertThat(answer.get("content").asString()).isEqualTo("린넨 레귤러 셔츠를 추천합니다.");
		assertThat(answer.has("created_at")).isTrue();
		JsonNode citation = answer.get("citations").get(0);
		assertThat(citation.get("id").asString()).isEqualTo("P-1023");
		assertThat(citation.get("kind").asString()).isEqualTo("product");
		assertThat(citation.get("card").get("price").asInt()).isEqualTo(45000);
	}

	@Test
	void 없는_대화의_메시지는_404_Problem() throws Exception {
		assertProblem(get("/api/chat/conversations/" + UUID.randomUUID() + "/messages"), 404, "NOT_FOUND");
		assertProblem(get("/api/chat/conversations/not-a-uuid/messages"), 404, "NOT_FOUND");
	}

	@Test
	void 피드백은_201로_저장되고_다시_누르면_덮어쓴다() throws Exception {
		HttpResponse<String> first = postJson("/api/chat/feedback",
				"{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"up\"}");
		assertThat(first.statusCode()).isEqualTo(201);
		JsonNode f1 = JSON.readTree(first.body());
		assertThat(f1.get("message_id").asString()).isEqualTo(this.s1Answer.toString());
		assertThat(f1.get("rating").asString()).isEqualTo("up");
		assertThat(UUID.fromString(f1.get("id").asString())).isNotNull();
		assertThat(f1.has("created_at")).isTrue();

		HttpResponse<String> second = postJson("/api/chat/feedback",
				"{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"down\"}");
		assertThat(second.statusCode()).isEqualTo(201);
		JsonNode f2 = JSON.readTree(second.body());
		assertThat(f2.get("id").asString()).isEqualTo(f1.get("id").asString());
		assertThat(f2.get("rating").asString()).isEqualTo("down");
		assertThat(f2.get("created_at").asString()).isEqualTo(f1.get("created_at").asString());
		Long rows = this.jdbc.sql("SELECT COUNT(*) FROM chat.feedback").query(Long.class).single();
		assertThat(rows).isEqualTo(1L);
	}

	@Test
	void 피드백_검증_오류는_400_없는_메시지는_404() throws Exception {
		assertProblem(postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"meh\"}"),
				400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/feedback", "{\"rating\":\"up\"}"), 400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s1Answer + "\"}"), 400,
				"BAD_REQUEST");
		assertProblem(postJson("/api/chat/feedback", "not json"), 400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/feedback", "{\"message_id\":\"" + this.userMsg + "\",\"rating\":\"up\"}"),
				400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/feedback", "{\"message_id\":\"" + UUID.randomUUID() + "\",\"rating\":\"up\"}"),
				404, "NOT_FOUND");
	}

	@Test
	void 피드백_목록은_필터와_페이지를_지원한다() throws Exception {
		postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"up\"}");
		postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s3Answer + "\",\"rating\":\"down\"}");

		JsonNode all = JSON.readTree(get("/api/chat/feedback").body());
		assertThat(all.get("total").asInt()).isEqualTo(2);
		assertThat(all.get("page").asInt()).isZero();
		assertThat(all.get("size").asInt()).isEqualTo(20);
		// 마지막 평가 순
		assertThat(all.get("items").get(0).get("message_id").asString()).isEqualTo(this.s3Answer.toString());

		JsonNode down = JSON.readTree(get("/api/chat/feedback?rating=down").body());
		assertThat(down.get("total").asInt()).isEqualTo(1);
		JsonNode item = down.get("items").get(0);
		assertThat(item.get("rating").asString()).isEqualTo("down");
		assertThat(item.get("intent").asString()).isEqualTo("S3");
		assertThat(item.get("conversation_id").asString()).isEqualTo(this.convNew.toString());
		assertThat(item.get("message_excerpt").asString()).startsWith("온라인 구매");
		assertThat(item.has("id")).isTrue();
		assertThat(item.has("created_at")).isTrue();

		JsonNode s1 = JSON.readTree(get("/api/chat/feedback?intent=S1&page=0&size=1").body());
		assertThat(s1.get("total").asInt()).isEqualTo(1);
		assertThat(s1.get("items").get(0).get("message_id").asString()).isEqualTo(this.s1Answer.toString());

		JsonNode empty = JSON.readTree(get("/api/chat/feedback?page=5").body());
		assertThat(empty.get("items")).isEmpty();
		assertThat(empty.get("total").asInt()).isEqualTo(2);
	}

	@Test
	void 피드백_목록_파라미터_검증은_400() throws Exception {
		assertProblem(get("/api/chat/feedback?rating=great"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/feedback?intent=S9"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/feedback?size=500"), 400, "BAD_REQUEST");
		assertProblem(get("/api/chat/feedback?page=-3"), 400, "BAD_REQUEST");
	}

	@Test
	void 통계는_시나리오별_up_down_비율() throws Exception {
		UUID extra = insertMessage(this.convOld, "assistant", "추가 답변", "S1", "[]");
		postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s1Answer + "\",\"rating\":\"up\"}");
		postJson("/api/chat/feedback", "{\"message_id\":\"" + extra + "\",\"rating\":\"down\"}");
		postJson("/api/chat/feedback", "{\"message_id\":\"" + this.s3Answer + "\",\"rating\":\"up\"}");

		HttpResponse<String> response = get("/api/chat/feedback/stats");
		assertThat(response.statusCode()).isEqualTo(200);
		JsonNode stats = JSON.readTree(response.body());
		assertThat(stats).hasSize(2);
		JsonNode s1 = stats.get(0);
		assertThat(s1.get("intent").asString()).isEqualTo("S1");
		assertThat(s1.get("up").asInt()).isEqualTo(1);
		assertThat(s1.get("down").asInt()).isEqualTo(1);
		assertThat(s1.get("up_ratio").asDouble()).isEqualTo(0.5);
		JsonNode s3 = stats.get(1);
		assertThat(s3.get("intent").asString()).isEqualTo("S3");
		assertThat(s3.get("up_ratio").asDouble()).isEqualTo(1.0);
	}

	@Test
	void 스트림_요청_검증_오류는_스트림_시작_전_400_Problem() throws Exception {
		assertProblem(postJson("/api/chat/stream", "{\"message\":\"안녕\"}"), 400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream", "{\"message\":\"\",\"user_type\":\"customer\"}"), 400,
				"BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream", "{\"message\":\"" + "가".repeat(2001) + "\",\"user_type\":\"customer\"}"),
				400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream", "{\"message\":\"안녕\",\"user_type\":\"admin\"}"), 400,
				"BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream",
				"{\"message\":\"안녕\",\"user_type\":\"marketer\",\"channel\":\"tiktok\"}"), 400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream",
				"{\"message\":\"안녕\",\"user_type\":\"marketer\",\"tone\":\"" + "a".repeat(51) + "\"}"), 400,
				"BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream",
				"{\"message\":\"안녕\",\"user_type\":\"customer\",\"conversation_id\":\"nope\"}"), 400, "BAD_REQUEST");
		assertProblem(postJson("/api/chat/stream", "{\"message\":\"안녕\",\"user_type\":\"customer\",\"conversation_id\":\""
				+ UUID.randomUUID() + "\"}"), 400, "BAD_REQUEST");
		// 검증 실패 시 하위 호출·저장 없음
		assertThat(ORCHESTRATOR.requests).isEmpty();
		Long users = this.jdbc.sql("SELECT COUNT(*) FROM chat.message WHERE content = '안녕'").query(Long.class).single();
		assertThat(users).isZero();
	}

	@Test
	void 준비_상태_엔드포인트는_DB를_포함한다() throws Exception {
		HttpResponse<String> response = get("/actuator/health/readiness");
		assertThat(response.statusCode()).isEqualTo(200);
		assertThat(JSON.readTree(response.body()).get("status").asString()).isEqualTo("UP");
		HealthEndpointGroup readiness = this.healthGroups.get("readiness");
		assertThat(readiness).isNotNull();
		assertThat(readiness.isMember("db")).isTrue();
		assertThat(readiness.isMember("readinessState")).isTrue();
	}

	private String requestIdEcho(String requestId) throws Exception {
		return SseClient.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + this.port + "/api/chat/conversations"))
			.header("X-Request-Id", requestId)
			.timeout(Duration.ofSeconds(10))
			.GET()
			.build()).headers().firstValue("X-Request-Id").orElseThrow();
	}

	@Test
	void 요청_ID는_1에서_64자_허용문자만_받고_아니면_UUID로_바꾼다() throws Exception {
		String max = "a".repeat(64);
		assertThat(requestIdEcho(max)).isEqualTo(max);
		assertThat(requestIdEcho("Req.1_a:b-c")).isEqualTo("Req.1_a:b-c");
		String tooLong = "a".repeat(65);
		String replaced = requestIdEcho(tooLong);
		assertThat(replaced).isNotEqualTo(tooLong);
		assertThat(UUID.fromString(replaced).toString()).isEqualTo(replaced);
		String badChars = requestIdEcho("bad id/<script>");
		assertThat(UUID.fromString(badChars).toString()).isEqualTo(badChars);
	}

}
