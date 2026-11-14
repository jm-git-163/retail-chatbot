package com.moa.retail.chat.support;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 가짜 agent-orchestrator(`POST /agent/stream`). JDK HttpServer 로 SSE 를 이벤트마다 flush 하며 시간차를 두고 보낸다.
 * 요청 본문의 message 에 든 시나리오 키워드(`scenario:xxx`)로 동작을 고른다. 이벤트별 송신 시각(nanoTime)을 기록한다.
 */
public final class FakeOrchestrator {

	public static final long TOKEN_GAP_MS = 250;

	public static final int TOKEN_COUNT = 5;

	private static final JsonMapper JSON = JsonMapper.builder().build();

	private final HttpServer server;

	public final List<Long> sendTimes = new CopyOnWriteArrayList<>();

	public final List<Recorded> requests = new CopyOnWriteArrayList<>();

	public volatile CountDownLatch disconnected = new CountDownLatch(1);

	public record Recorded(String requestId, JsonNode body) {
	}

	private FakeOrchestrator(HttpServer server) {
		this.server = server;
	}

	public static FakeOrchestrator start() {
		try {
			HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
			server.setExecutor(Executors.newCachedThreadPool());
			FakeOrchestrator fake = new FakeOrchestrator(server);
			server.createContext("/agent/stream", fake::handle);
			server.start();
			return fake;
		}
		catch (IOException ex) {
			throw new IllegalStateException(ex);
		}
	}

	public String baseUrl() {
		return "http://127.0.0.1:" + this.server.getAddress().getPort();
	}

	public void reset() {
		this.sendTimes.clear();
		this.requests.clear();
		this.disconnected = new CountDownLatch(1);
	}

	public Recorded lastRequest() {
		return this.requests.get(this.requests.size() - 1);
	}

	private void handle(HttpExchange exchange) throws IOException {
		JsonNode body = JSON.readTree(exchange.getRequestBody().readAllBytes());
		this.requests.add(new Recorded(exchange.getRequestHeaders().getFirst("X-Request-Id"), body));
		String message = body.path("message").asString("");
		String scenario = message.contains("scenario:") ? message.replaceAll("(?s).*scenario:(\\w+).*", "$1")
				: "normal";
		try {
			switch (scenario) {
				case "http503" -> plain(exchange, 503, "{\"code\":\"UNAVAILABLE\",\"message\":\"down\"}");
				case "http400" -> plain(exchange, 400, "{\"code\":\"BAD_REQUEST\",\"message\":\"bad\"}");
				case "http429" -> plain(exchange, 429, "{\"code\":\"RATE_LIMITED\",\"message\":\"slow down\"}");
				default -> sse(exchange, scenario);
			}
		}
		finally {
			exchange.close();
		}
	}

	private void plain(HttpExchange exchange, int status, String json) throws IOException {
		byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
		exchange.getResponseHeaders().add("Content-Type", "application/json");
		exchange.sendResponseHeaders(status, bytes.length);
		exchange.getResponseBody().write(bytes);
	}

	private void sse(HttpExchange exchange, String scenario) throws IOException {
		exchange.getResponseHeaders().add("Content-Type", "text/event-stream");
		exchange.sendResponseHeaders(200, 0);
		OutputStream raw = exchange.getResponseBody();
		boolean buffered = "buffered".equals(scenario);
		ByteArrayOutputStream buffer = new ByteArrayOutputStream();
		OutputStream out = buffered ? buffer : raw;
		try {
			if ("nointent".equals(scenario)) {
				// router 가 끝나기 전(intent 모름)에 끊긴다
				send(out, 0, "agent", "{\"type\":\"agent\",\"node\":\"router\",\"status\":\"start\"}");
				sleep(TOKEN_GAP_MS);
				return;
			}
			send(out, 0, "agent", "{\"type\":\"agent\",\"node\":\"router\",\"status\":\"end\",\"intent\":\"S1\"}");
			switch (scenario) {
				case "stall" -> {
					// 아무 이벤트도 보내지 않고 버틴다. SSE 주석으로 연결 생존을 확인해 끊김(취소 전파)을 감지한다.
					for (int i = 0; i < 60; i++) {
						sleep(100);
						raw.write(": keepalive\n\n".getBytes(StandardCharsets.UTF_8));
						raw.flush();
					}
					return;
				}
				case "long" -> {
					for (int i = 0; i < 100; i++) {
						sleep(100);
						send(out, i + 1, "token", token(i, "조각" + i + " "));
					}
					return;
				}
				case "error" -> {
					sleep(TOKEN_GAP_MS);
					send(out, 1, "token", token(0, "첫 문장입니다. "));
					sleep(TOKEN_GAP_MS);
					send(out, 2, "error",
							"{\"type\":\"error\",\"code\":\"LLM_STREAM_INTERRUPTED\",\"message\":\"생성 중단\",\"retryable\":true,\"request_id\":\"from-orchestrator\"}");
					return;
				}
				case "error0" -> {
					// router 는 끝났지만(intent S1) 첫 token 전에 하위가 오류로 끝낸다
					sleep(TOKEN_GAP_MS);
					send(out, 1, "error",
							"{\"type\":\"error\",\"code\":\"LLM_STREAM_INTERRUPTED\",\"message\":\"생성 중단\",\"retryable\":true,\"request_id\":\"from-orchestrator\"}");
					return;
				}
				case "eof0" -> {
					// router 는 끝났지만 첫 token 전에 연결이 끝난다(chat 이 LLM_STREAM_INTERRUPTED 판정)
					sleep(TOKEN_GAP_MS);
					return;
				}
				case "eof" -> {
					sleep(TOKEN_GAP_MS);
					send(out, 1, "token", token(0, "끊기기 전 문장. "));
					return;
				}
				default -> {
					// normal · buffered · pii · s4 등: token × N → citation → done
				}
			}
			for (int i = 0; i < TOKEN_COUNT; i++) {
				sleep(TOKEN_GAP_MS);
				send(out, i + 1, "token", token(i, "문장" + i + ". "));
			}
			if ("reset".equals(scenario)) {
				send(out, 6, "reset", "{\"type\":\"reset\",\"reason\":\"재생성\"}");
				send(out, 7, "token", token(0, "다시 쓴 답변."));
			}
			send(out, 8, "citation",
					"{\"type\":\"citation\",\"id\":\"P-1023\",\"kind\":\"product\",\"title\":\"린넨 레귤러 셔츠\",\"card\":{\"name\":\"린넨 레귤러 셔츠\",\"price\":45000,\"material\":\"린넨 100%\"}}");
			send(out, 9, "citation",
					"{\"type\":\"citation\",\"id\":\"FAQ-03\",\"kind\":\"faq\",\"title\":\"교환 FAQ\",\"source\":\"FAQ-03\"}");
			send(out, 10, "done",
					"{\"type\":\"done\",\"intent\":\"S1\",\"citations\":[\"P-1023\",\"FAQ-03\"],\"needs_check\":false,\"usage\":{\"model\":\"chat-large\",\"prompt_tokens\":812,\"completion_tokens\":143},\"request_id\":\""
							+ this.lastRequest().requestId() + "\"}");
			if (buffered) {
				raw.write(buffer.toByteArray());
				raw.flush();
			}
		}
		catch (IOException ex) {
			// 클라이언트(chat-service)가 연결을 닫았다 = 취소가 하위로 전파됐다.
			this.disconnected.countDown();
		}
	}

	private static String token(int seq, String text) {
		return "{\"type\":\"token\",\"seq\":" + seq + ",\"text\":\"" + text + "\"}";
	}

	private void send(OutputStream out, int id, String event, String data) throws IOException {
		out.write(("id: " + id + "\nevent: " + event + "\ndata: " + data + "\n\n").getBytes(StandardCharsets.UTF_8));
		out.flush();
		this.sendTimes.add(System.nanoTime());
	}

	private static void sleep(long ms) {
		try {
			Thread.sleep(ms);
		}
		catch (InterruptedException ex) {
			Thread.currentThread().interrupt();
		}
	}

	public List<Long> sendTimesSnapshot() {
		return new ArrayList<>(this.sendTimes);
	}

}
