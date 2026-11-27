package com.moa.retail.catalog;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatNoException;

/** X-Request-Id(MDC·응답 헤더·JSON 로그) · readiness · 경로 404 · 읽기 전용. */
@ExtendWith(OutputCaptureExtension.class)
class CommonApiTest extends IntegrationTestBase {

	@Test
	void incomingRequestIdIsEchoedAndLoggedAsJson(CapturedOutput output) {
		String requestId = "it-" + UUID.randomUUID();
		Resp r = get("/api/catalog/categories", Map.of("X-Request-Id", requestId));
		assertThat(r.status()).isEqualTo(200);
		assertThat(r.header("X-Request-Id")).isEqualTo(requestId);

		// 접근 로그 1줄이 JSON 이고 requestId·service·msg 필드를 가진다
		List<Map<String, Object>> lines = output.getOut()
			.lines()
			.filter((l) -> l.startsWith("{") && l.contains(requestId))
			.map((l) -> (Map<String, Object>) parse(l))
			.toList();
		assertThat(lines).isNotEmpty();
		assertThat(lines).anySatisfy((line) -> {
			assertThat(line).containsEntry("requestId", requestId)
				.containsEntry("service", "catalog-service")
				.containsEntry("level", "INFO")
				.containsKeys("ts", "msg");
			assertThat((String) line.get("msg")).contains("path=/api/catalog/categories").contains("status=200");
		});
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> parse(String line) {
		return (Map<String, Object>) JSON.readValue(line, Map.class);
	}

	@Test
	void missingOrInvalidRequestIdIsGenerated() {
		Resp none = get("/api/catalog/categories");
		assertThatNoException().isThrownBy(() -> UUID.fromString(none.header("X-Request-Id")));

		Resp invalid = get("/api/catalog/categories", Map.of("X-Request-Id", "bad id with spaces"));
		assertThat(invalid.header("X-Request-Id")).isNotEqualTo("bad id with spaces");
		assertThatNoException().isThrownBy(() -> UUID.fromString(invalid.header("X-Request-Id")));
	}

	/** 요청 ID 길이 정책(F3): 64자는 그대로, 65자·70자는 새 UUID. */
	@Test
	void requestIdLengthLimitIs64() {
		String id64 = "a".repeat(64);
		assertThat(get("/api/catalog/categories", Map.of("X-Request-Id", id64)).header("X-Request-Id")).isEqualTo(id64);
		for (int len : new int[] { 65, 70 }) {
			String tooLong = "b".repeat(len);
			String echoed = get("/api/catalog/categories", Map.of("X-Request-Id", tooLong)).header("X-Request-Id");
			assertThat(echoed).as(len + "자").isNotEqualTo(tooLong);
			assertThatNoException().isThrownBy(() -> UUID.fromString(echoed));
		}
	}

	@Test
	void errorProblemCarriesSameRequestId() {
		Resp r = get("/api/catalog/products/P-0000", Map.of("X-Request-Id", "err-check-1"));
		assertThat(r.status()).isEqualTo(404);
		assertThat(r.header("X-Request-Id")).isEqualTo("err-check-1");
		assertThat(r.json()).containsEntry("request_id", "err-check-1");
	}

	@Test
	void readinessAndLivenessAreUp() {
		Resp readiness = get("/actuator/health/readiness");
		assertThat(readiness.status()).isEqualTo(200);
		assertThat(readiness.json()).containsEntry("status", "UP");
		Resp liveness = get("/actuator/health/liveness");
		assertThat(liveness.status()).isEqualTo(200);
		assertThat(liveness.json()).containsEntry("status", "UP");
	}

	@Test
	void unknownPathIs404Problem() {
		Resp r = get("/api/catalog/unknown");
		assertThat(r.status()).isEqualTo(404);
		assertThat(r.json()).containsEntry("code", "NOT_FOUND");
	}

	@Test
	void writeMethodsAreRejected() throws IOException, InterruptedException {
		HttpResponse<String> response = HttpClient.newHttpClient()
			.send(HttpRequest.newBuilder(URI.create(baseUrl() + "/api/catalog/products"))
				.POST(HttpRequest.BodyPublishers.ofString("{}"))
				.header("Content-Type", "application/json")
				.build(), HttpResponse.BodyHandlers.ofString());
		assertThat(response.statusCode()).isEqualTo(405);
	}

}
