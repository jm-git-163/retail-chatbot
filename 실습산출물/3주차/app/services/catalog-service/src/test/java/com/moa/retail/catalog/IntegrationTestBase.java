package com.moa.retail.catalog;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpHeaders;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.List;
import java.util.Map;

import com.moa.retail.catalog.support.MutableClock;
import org.junit.jupiter.api.BeforeEach;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.context.annotation.Primary;
import org.springframework.core.env.Environment;

/**
 * 공통 통합 테스트 기반: Testcontainers PostgreSQL(postgres:17.2-alpine) + Flyway V1 + ddl-auto=validate + 시작 시 시드 적재
 * (SEED_DIR = app/data/seed) + 실제 HTTP(임의 포트). 모든 하위 클래스가 같은 설정이라 Spring 컨텍스트·컨테이너를 공유한다.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
		properties = { "catalog.seed.on-start=true", "catalog.seed.dir=${test.seed.dir}" })
@Import({ TestcontainersConfiguration.class, IntegrationTestBase.ClockTestConfig.class })
public abstract class IntegrationTestBase {

	/** 시드 유효 기간(데이터설계서 §5.3) 안의 기준 시각. */
	protected static final Instant DEFAULT_NOW = OffsetDateTime.parse("2026-11-14T12:00:00+09:00").toInstant();

	protected static final ObjectMapper JSON = JsonMapper.builder().build();

	private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5)).build();

	@Autowired
	protected Environment environment;

	@Autowired
	protected MutableClock clock;

	@TestConfiguration(proxyBeanMethods = false)
	static class ClockTestConfig {

		@Bean
		@Primary
		MutableClock mutableClock() {
			return new MutableClock(DEFAULT_NOW, ZoneId.of("Asia/Seoul"));
		}

	}

	@BeforeEach
	void resetClock() {
		this.clock.set(DEFAULT_NOW);
	}

	protected String baseUrl() {
		return "http://localhost:" + this.environment.getProperty("local.server.port");
	}

	/** GET path?k1=v1&k2=v2 (값은 UTF-8 URL 인코딩). */
	protected Resp get(String path, String... keyValues) {
		return get(path, Map.of(), keyValues);
	}

	protected Resp get(String path, Map<String, String> headers, String... keyValues) {
		StringBuilder uri = new StringBuilder(baseUrl()).append(path);
		for (int i = 0; i < keyValues.length; i += 2) {
			uri.append((i == 0) ? '?' : '&')
				.append(keyValues[i])
				.append('=')
				.append(URLEncoder.encode(keyValues[i + 1], StandardCharsets.UTF_8));
		}
		return getRaw(uri.toString(), headers);
	}

	/** 인코딩하지 않은 URI 그대로(예: activeAt 의 '+' 를 일부러 인코딩하지 않는 경우). */
	protected Resp getRaw(String uri, Map<String, String> headers) {
		// 첫 /v3/api-docs 생성은 10초를 넘긴 적이 있어(1차 실행 timeout) 여유를 둔다
		HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create(uri)).timeout(Duration.ofSeconds(60)).GET();
		headers.forEach(builder::header);
		try {
			HttpResponse<String> response = HTTP.send(builder.build(),
					HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
			String body = response.body();
			Object parsed = (body == null || body.isBlank()) ? null : JSON.readValue(body, Object.class);
			return new Resp(response.statusCode(), response.headers(), body, parsed);
		}
		catch (IOException ex) {
			throw new IllegalStateException(ex);
		}
		catch (InterruptedException ex) {
			Thread.currentThread().interrupt();
			throw new IllegalStateException(ex);
		}
	}

	@SuppressWarnings("unchecked")
	public record Resp(int status, HttpHeaders headers, String raw, Object body) {

		public Map<String, Object> json() {
			return (Map<String, Object>) this.body;
		}

		public List<Map<String, Object>> list() {
			return (List<Map<String, Object>>) this.body;
		}

		public List<Map<String, Object>> items() {
			return (List<Map<String, Object>>) json().get("items");
		}

		public List<String> itemIds() {
			return items().stream().map((m) -> (String) m.get("id")).toList();
		}

		public long total() {
			return ((Number) json().get("total")).longValue();
		}

		public String header(String name) {
			return this.headers.firstValue(name).orElse(null);
		}

	}

}
