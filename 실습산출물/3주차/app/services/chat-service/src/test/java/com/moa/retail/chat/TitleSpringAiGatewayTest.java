package com.moa.retail.chat;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.domain.ConversationEntity;
import com.moa.retail.chat.domain.ConversationRepository;
import com.moa.retail.chat.title.TitleService;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 실제 Spring AI 2.0.1 OpenAI 클라이언트를 가짜 ai-gateway(OpenAI 호환 /v1/chat/completions)에 붙여
 * application.properties 의 설정 키(base-url·api-key·model·timeout)가 실제로 먹는지 확인한다.
 */
@SpringBootTest(properties = { "chat.title.timeout=3s" })
@Import(TestcontainersConfiguration.class)
class TitleSpringAiGatewayTest {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	private static final List<Captured> CAPTURED = new CopyOnWriteArrayList<>();

	private static volatile int nextStatus = 200;

	private static final HttpServer GATEWAY = startGateway();

	record Captured(String path, String authorization, String requestId, JsonNode body) {
	}

	@DynamicPropertySource
	static void gateway(DynamicPropertyRegistry registry) {
		// application.properties 가 읽는 환경 변수 이름 그대로 넣는다
		registry.add("AI_GATEWAY_URL", () -> "http://127.0.0.1:" + GATEWAY.getAddress().getPort());
		registry.add("LITELLM_MASTER_KEY", () -> "sk-test-placeholder");
	}

	@Autowired
	TitleService titleService;

	@Autowired
	ConversationRepository conversations;

	@BeforeEach
	void reset() {
		CAPTURED.clear();
		nextStatus = 200;
	}

	@AfterAll
	static void stop() {
		GATEWAY.stop(0);
	}

	private static HttpServer startGateway() {
		try {
			HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
			server.createContext("/", TitleSpringAiGatewayTest::handle);
			server.start();
			return server;
		}
		catch (IOException ex) {
			throw new IllegalStateException(ex);
		}
	}

	private static void handle(HttpExchange exchange) throws IOException {
		byte[] in = exchange.getRequestBody().readAllBytes();
		CAPTURED.add(new Captured(exchange.getRequestURI().getPath(),
				exchange.getRequestHeaders().getFirst("Authorization"),
				exchange.getRequestHeaders().getFirst("X-Request-Id"), JSON.readTree(in)));
		String body = (nextStatus == 200) ? """
				{"id":"chatcmpl-test","object":"chat.completion","created":1763100000,"model":"chat-small",
				 "choices":[{"index":0,"message":{"role":"assistant","content":"여름 린넨 셔츠 추천","refusal":null},
				             "finish_reason":"stop","logprobs":null}],
				 "usage":{"prompt_tokens":20,"completion_tokens":6,"total_tokens":26}}"""
				: "{\"error\":{\"message\":\"upstream down\",\"type\":\"server_error\"}}";
		byte[] out = body.getBytes(StandardCharsets.UTF_8);
		exchange.getResponseHeaders().add("Content-Type", "application/json");
		exchange.sendResponseHeaders(nextStatus, out.length);
		exchange.getResponseBody().write(out);
		exchange.close();
	}

	@Test
	void 설정한_게이트웨이_주소_키_모델_별칭으로_호출하고_제목을_저장한다() throws Exception {
		UUID id = this.conversations.save(new ConversationEntity("customer", OffsetDateTime.now())).getId();

		String title = this.titleService.generateAsync(id, "여름 출근용 린넨 셔츠 추천해 줘", "gw-req-1")
			.get(10, TimeUnit.SECONDS);

		assertThat(title).isEqualTo("여름 린넨 셔츠 추천");
		assertThat(this.conversations.findById(id).orElseThrow().getTitle()).isEqualTo("여름 린넨 셔츠 추천");
		assertThat(CAPTURED).hasSize(1);
		Captured call = CAPTURED.get(0);
		assertThat(call.path()).isEqualTo("/v1/chat/completions");
		assertThat(call.authorization()).isEqualTo("Bearer sk-test-placeholder");
		assertThat(call.requestId()).isEqualTo("gw-req-1");
		assertThat(call.body().get("model").asString()).isEqualTo("chat-small");
		// 설계서 §3.3: 본문 metadata.request_id
		assertThat(call.body().at("/metadata/request_id").asString()).isEqualTo("gw-req-1");
		assertThat(call.body().toString()).contains("여름 출근용 린넨 셔츠 추천해 줘");
	}

	@Test
	void 게이트웨이가_5xx면_재시도_없이_대체_제목() throws Exception {
		nextStatus = 500;
		UUID id = this.conversations.save(new ConversationEntity("customer", OffsetDateTime.now())).getId();

		String title = this.titleService.generateAsync(id, "반품 정책 알려 줘", "gw-req-2").get(10, TimeUnit.SECONDS);

		assertThat(title).isEqualTo("반품 정책 알려 줘");
		assertThat(CAPTURED).hasSize(1);
	}

}
