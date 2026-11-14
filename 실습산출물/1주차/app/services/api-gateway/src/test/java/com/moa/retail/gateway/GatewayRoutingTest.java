package com.moa.retail.gateway;

import com.moa.retail.gateway.support.StubUpstream;
import com.moa.retail.gateway.support.TestHttp;
import com.moa.retail.gateway.support.TestHttp.SseResult;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.cloud.gateway.route.RouteLocator;
import org.springframework.cloud.gateway.route.builder.RouteLocatorBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import reactor.core.publisher.Mono;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 라우팅·X-Request-Id·SSE 무버퍼·타임아웃·CORS·health 를 실제 HTTP 로 판정한다.
 * 하위 서비스는 {@link StubUpstream}(JDK HttpServer, 실제 TCP)로 띄운다.
 * 테스트 시간을 줄이려고 전역 응답 타임아웃을 1s, catalog 라우트 타임아웃을 2.5s 로 줄인다
 * (운영 기본값 10s·5s 는 DefaultConfigTest 가 확인).
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(GatewayRoutingTest.BufferedRouteConfig.class)
@ExtendWith(OutputCaptureExtension.class)
class GatewayRoutingTest {

    static final StubUpstream CHAT = new StubUpstream("chat");
    static final StubUpstream CATALOG = new StubUpstream("catalog");

    static final Pattern UUID_PATTERN =
            Pattern.compile("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$");
    static final JsonMapper JSON = JsonMapper.builder().build();
    static final String ALLOWED_ORIGIN = "http://localhost:5173";

    @DynamicPropertySource
    static void props(DynamicPropertyRegistry r) {
        // 환경 변수 이름 그대로 넣는다 = 환경 변수로 덮어쓰기 경로를 같이 검증
        r.add("CHAT_SERVICE_URL", CHAT::baseUrl);
        r.add("CATALOG_SERVICE_URL", CATALOG::baseUrl);
        r.add("GATEWAY_RESPONSE_TIMEOUT", () -> "1s");
        r.add("CATALOG_RESPONSE_TIMEOUT_MS", () -> "2500");
    }

    /**
     * 음성 대조용 라우트: ModifyResponseBody(String→String)는 본문 전체를 모은 뒤 내보낸다(= 버퍼링).
     * SSE 순차 단언이 버퍼링을 실제로 잡아내는지 확인하는 데만 쓴다.
     */
    @TestConfiguration
    static class BufferedRouteConfig {
        @Bean
        RouteLocator bufferedTestRoute(RouteLocatorBuilder builder) {
            return builder.routes()
                    .route("test-buffered", r -> r.path("/test-buffered/stream")
                            .filters(f -> f.setPath("/api/chat/stream")
                                    .modifyResponseBody(String.class, String.class, (ex, body) -> Mono.just(body)))
                            .metadata("response-timeout", -1)
                            .uri(CHAT.baseUrl()))
                    .build();
        }
    }

    @Value("${local.server.port}")
    int port;

    TestHttp http;

    @BeforeEach
    void setUp() {
        http = new TestHttp(port);
        CHAT.reset();
        CATALOG.reset();
    }

    @AfterAll
    static void tearDown() {
        CHAT.close();
        CATALOG.close();
    }

    // ---------- 라우팅 ----------

    @Test
    void chatConversationsRoutesToChatService() {
        HttpResponse<String> resp = http.get("/api/chat/conversations");

        assertThat(resp.statusCode()).isEqualTo(200);
        assertThat(resp.body()).contains("\"service\":\"chat\"").contains("\"path\":\"/api/chat/conversations\"");
        assertThat(CHAT.requestsWithPath("/api/chat/conversations")).hasSize(1);
        assertThat(CATALOG.requests()).isEmpty();
    }

    @Test
    void catalogProductsRoutesToCatalogService() {
        HttpResponse<String> resp = http.get("/api/catalog/products?q=linen");

        assertThat(resp.statusCode()).isEqualTo(200);
        assertThat(resp.body()).contains("\"service\":\"catalog\"").contains("\"path\":\"/api/catalog/products\"");
        assertThat(CATALOG.requestsWithPath("/api/catalog/products")).hasSize(1);
        assertThat(CHAT.requests()).isEmpty();
    }

    @Test
    void catalogIsGetOnly() {
        HttpResponse<String> resp = http.send(http.request("/api/catalog/products")
                .POST(java.net.http.HttpRequest.BodyPublishers.ofString("{}"))
                .header("Content-Type", "application/json").build());

        assertThat(resp.statusCode()).isEqualTo(404);
        assertThat(CATALOG.requests()).isEmpty();
    }

    @Test
    void unknownPathIsNotRouted() {
        HttpResponse<String> resp = http.get("/api/agent/stream");

        assertThat(resp.statusCode()).isEqualTo(404);
        assertThat(CHAT.requests()).isEmpty();
        assertThat(CATALOG.requests()).isEmpty();
    }

    // ---------- X-Request-Id ----------

    @Test
    void requestIdGeneratedWhenMissing() {
        HttpResponse<String> resp = http.get("/api/chat/conversations");

        List<String> responseIds = resp.headers().allValues("X-Request-Id");
        assertThat(responseIds).hasSize(1);
        String id = responseIds.get(0);
        assertThat(id).matches(UUID_PATTERN);
        // 하위 요청에도 같은 값 하나 (하위가 응답에 넣은 upstream-overwrite 는 게이트웨이 값으로 덮인다)
        assertThat(CHAT.requestsWithPath("/api/chat/conversations").get(0).requestIds()).containsExactly(id);
    }

    @Test
    void requestIdGeneratedPerRequest() {
        String a = http.get("/api/catalog/products").headers().firstValue("X-Request-Id").orElseThrow();
        String b = http.get("/api/catalog/products").headers().firstValue("X-Request-Id").orElseThrow();
        assertThat(a).isNotEqualTo(b);
    }

    @Test
    void requestIdKeptWhenValid() {
        String given = "client-req_01.abc:XYZ";
        HttpResponse<String> resp = http.send(http.request("/api/catalog/products")
                .header("X-Request-Id", given).GET().build());

        assertThat(resp.headers().allValues("X-Request-Id")).containsExactly(given);
        assertThat(CATALOG.requestsWithPath("/api/catalog/products").get(0).requestIds()).containsExactly(given);
    }

    @Test
    void requestIdReplacedWhenInvalid() {
        String badChars = "bad id <script>";
        for (String given : List.of("a".repeat(129), badChars)) {
            CATALOG.reset();
            HttpResponse<String> resp = http.send(http.request("/api/catalog/products")
                    .header("X-Request-Id", given).GET().build());

            String id = resp.headers().firstValue("X-Request-Id").orElseThrow();
            assertThat(id).isNotEqualTo(given).matches(UUID_PATTERN);
            assertThat(CATALOG.requests().get(0).requestIds()).containsExactly(id);
        }
    }

    /** 상한 64자(chat-service request_id VARCHAR(64)와 같음): 64자는 유지. */
    @Test
    void requestIdBoundaryLength64IsKept() {
        String given = "b".repeat(64);
        HttpResponse<String> resp = http.send(http.request("/api/chat/conversations")
                .header("X-Request-Id", given).GET().build());

        assertThat(resp.headers().allValues("X-Request-Id")).containsExactly(given);
        assertThat(CHAT.requestsWithPath("/api/chat/conversations").get(0).requestIds()).containsExactly(given);
    }

    /** 65자·70자는 새 UUID 로 바뀌고, 하위 요청 헤더와 응답 헤더에 같은 새 값이 들어간다. */
    @Test
    void requestIdOver64IsReplacedConsistently() {
        for (int len : List.of(65, 70)) {
            CHAT.reset();
            String given = "c".repeat(len);
            HttpResponse<String> resp = http.send(http.request("/api/chat/conversations")
                    .header("X-Request-Id", given).GET().build());

            List<String> responseIds = resp.headers().allValues("X-Request-Id");
            assertThat(responseIds).as("len=%d", len).hasSize(1);
            String id = responseIds.get(0);
            assertThat(id).as("len=%d", len).isNotEqualTo(given).matches(UUID_PATTERN);
            assertThat(CHAT.requestsWithPath("/api/chat/conversations").get(0).requestIds())
                    .as("len=%d", len).containsExactly(id);
        }
    }

    // ---------- 구조화 로그 ----------

    @Test
    void logsAreJsonWithRequestId(CapturedOutput output) throws Exception {
        String given = "log-check-" + System.nanoTime();
        http.send(http.request("/api/chat/conversations").header("X-Request-Id", given).GET().build());

        List<JsonNode> lines = new ArrayList<>();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        while (System.nanoTime() < deadline) {
            lines = jsonLinesContaining(output.getOut(), given);
            boolean access = lines.stream().anyMatch(n -> n.path("msg").asString("").startsWith("request "));
            boolean upstream = lines.stream().anyMatch(n -> n.path("msg").asString("").startsWith("upstream completed"));
            if (access && upstream) {
                break;
            }
            Thread.sleep(50);
        }
        // 설계서 §7 로그 필드: ts·level·service·requestId·msg 가 최상위에 있고, ECS 필드는 없어야 한다
        assertThat(lines).isNotEmpty();
        assertThat(lines).allSatisfy(n -> {
            assertThat(n.path("ts").isString()).as("ts").isTrue();
            assertThat(java.time.Instant.parse(n.path("ts").asString())).isNotNull();
            assertThat(n.path("level").asString("")).isEqualTo("INFO");
            assertThat(n.path("service").asString("")).isEqualTo("api-gateway");
            assertThat(n.path("requestId").asString("")).isEqualTo(given);
            assertThat(n.path("msg").isString()).as("msg").isTrue();
            assertThat(n.has("@timestamp")).as("@timestamp(ECS/logstash 원래 이름)").isFalse();
            assertThat(n.has("message")).as("message(원래 이름)").isFalse();
            assertThat(n.has("log")).as("log.level(ECS)").isFalse();
            assertThat(n.has("ecs")).as("ecs.version(ECS)").isFalse();
            assertThat(n.path("service").isObject()).as("service.name(ECS)").isFalse();
        });
        // 접근 로그(명시적 MDC)와 하위 응답 로그(Reactor Context → MDC 자동 전파) 둘 다 requestId 필드를 가져야 한다
        assertThat(lines).anySatisfy(n -> {
            assertThat(n.path("msg").asString("")).startsWith("request ");
            assertThat(n.path("requestId").asString("")).isEqualTo(given);
        });
        assertThat(lines).anySatisfy(n -> {
            assertThat(n.path("msg").asString("")).startsWith("upstream completed route=chat");
            assertThat(n.path("requestId").asString("")).isEqualTo(given);
        });
    }

    private static List<JsonNode> jsonLinesContaining(String out, String needle) {
        List<JsonNode> result = new ArrayList<>();
        for (String line : out.split("\\R")) {
            String t = line.trim();
            if (t.startsWith("{") && t.contains(needle)) {
                result.add(JSON.readTree(t));
            }
        }
        return result;
    }

    // ---------- SSE ----------

    /**
     * 하위가 300ms 간격으로 3개를 보낸다. 게이트웨이가 모았다가 보내면 첫 이벤트는 마지막 이벤트 송신 이후에야 도착한다.
     * 그래서 "첫 도착 < 마지막 송신" 과 "도착 간격이 400ms 이상 벌어짐" 은 버퍼링 시 실패한다
     * (음성 대조: sseAssertionDetectsBuffering).
     */
    @Test
    void sseIsStreamedWithoutBuffering() {
        SseResult r = http.postSse("/api/chat/stream?key=seq&gapMs=300&count=3", "{\"message\":\"hi\"}");

        assertThat(r.status()).isEqualTo(200);
        assertThat(r.contentType()).startsWith("text/event-stream");
        assertThat(r.requestId()).matches(UUID_PATTERN);
        assertThat(r.data()).hasSize(3);
        List<Long> sent = CHAT.sseSendTimes("seq");
        assertThat(sent).hasSize(3);
        assertThat(r.arrivals().get(0)).isLessThan(sent.get(2));
        assertThat(r.arrivals().get(2) - r.arrivals().get(0)).isGreaterThanOrEqualTo(Duration.ofMillis(400).toNanos());
        assertThat(CHAT.requestsWithPath("/api/chat/stream").get(0).requestIds()).containsExactly(r.requestId());
    }

    /** 음성 대조: 본문을 모으는 라우트에서는 위 단언 조건이 성립하지 않음을 확인한다. */
    @Test
    void sseAssertionDetectsBuffering() {
        SseResult r = http.postSse("/test-buffered/stream?key=buf&gapMs=300&count=3", "{\"message\":\"hi\"}");

        assertThat(r.status()).isEqualTo(200);
        assertThat(r.data()).hasSize(3);
        List<Long> sent = CHAT.sseSendTimes("buf");
        assertThat(sent).hasSize(3);
        assertThat(r.arrivals().get(0)).isGreaterThanOrEqualTo(sent.get(2));
    }

    /**
     * 전역 응답 타임아웃(테스트 1s)보다 긴 스트림: 헤더 1.2s 지연 + 이벤트 1.2s 간격 3개(≈3.6s).
     * chat-stream 라우트가 전역 타임아웃을 받으면 504 가 된다(음성 대조: SseTimeoutNegativeControlTest).
     */
    @Test
    void sseRouteIsNotCutByGlobalResponseTimeout() {
        long start = System.nanoTime();
        SseResult r = http.postSse("/api/chat/stream?key=long&headerDelayMs=1200&gapMs=1200&count=3",
                "{\"message\":\"long\"}");
        long elapsedMs = (System.nanoTime() - start) / 1_000_000;

        assertThat(r.status()).isEqualTo(200);
        assertThat(r.data()).hasSize(3);
        assertThat(elapsedMs).isGreaterThanOrEqualTo(3000);
    }

    // ---------- 타임아웃 ----------

    @Test
    void regularRouteTimesOutWith504() {
        long start = System.nanoTime();
        HttpResponse<String> resp = http.get("/api/chat/conversations?delayMs=2500");
        long elapsedMs = (System.nanoTime() - start) / 1_000_000;

        assertThat(resp.statusCode()).isEqualTo(504);
        assertThat(elapsedMs).isLessThan(2400); // 하위 응답(2.5s)을 기다리지 않고 1s 근처에서 끊는다
        assertThat(resp.headers().firstValue("X-Request-Id")).isPresent();
    }

    @Test
    void regularRouteWithinTimeoutSucceeds() {
        HttpResponse<String> resp = http.get("/api/chat/conversations?delayMs=300");
        assertThat(resp.statusCode()).isEqualTo(200);
    }

    /** catalog 라우트 metadata.response-timeout(테스트 2.5s)이 전역(1s)보다 우선한다. */
    @Test
    void routeMetadataTimeoutOverridesGlobal() {
        HttpResponse<String> ok = http.get("/api/catalog/products?delayMs=1500");
        assertThat(ok.statusCode()).isEqualTo(200);

        HttpResponse<String> cut = http.get("/api/catalog/products?delayMs=3500");
        assertThat(cut.statusCode()).isEqualTo(504);
    }

    // ---------- CORS ----------

    @Test
    void corsPreflightAllowedOrigin() {
        HttpResponse<String> resp = http.send(http.request("/api/chat/stream")
                .method("OPTIONS", java.net.http.HttpRequest.BodyPublishers.noBody())
                .header("Origin", ALLOWED_ORIGIN)
                .header("Access-Control-Request-Method", "POST")
                .header("Access-Control-Request-Headers", "content-type,x-request-id")
                .build());

        assertThat(resp.statusCode()).isEqualTo(200);
        assertThat(resp.headers().firstValue("Access-Control-Allow-Origin")).hasValue(ALLOWED_ORIGIN);
        assertThat(resp.headers().firstValue("Access-Control-Allow-Methods").orElse("")).contains("POST");
        assertThat(resp.headers().firstValue("Access-Control-Allow-Headers").orElse("").toLowerCase())
                .contains("content-type").contains("x-request-id");
        assertThat(CHAT.requests()).isEmpty(); // preflight 는 하위로 가지 않는다
    }

    @Test
    void corsPreflightOtherOriginRejected() {
        HttpResponse<String> resp = http.send(http.request("/api/chat/stream")
                .method("OPTIONS", java.net.http.HttpRequest.BodyPublishers.noBody())
                .header("Origin", "http://evil.example")
                .header("Access-Control-Request-Method", "POST")
                .build());

        assertThat(resp.statusCode()).isEqualTo(403);
        assertThat(resp.headers().firstValue("Access-Control-Allow-Origin")).isEmpty();
    }

    @Test
    void corsPreflightDisallowedMethodRejected() {
        HttpResponse<String> resp = http.send(http.request("/api/catalog/products")
                .method("OPTIONS", java.net.http.HttpRequest.BodyPublishers.noBody())
                .header("Origin", ALLOWED_ORIGIN)
                .header("Access-Control-Request-Method", "DELETE")
                .build());

        assertThat(resp.statusCode()).isEqualTo(403);
    }

    @Test
    void corsActualRequestFromAllowedOrigin() {
        HttpResponse<String> resp = http.send(http.request("/api/catalog/products")
                .header("Origin", ALLOWED_ORIGIN).GET().build());

        assertThat(resp.statusCode()).isEqualTo(200);
        assertThat(resp.headers().allValues("Access-Control-Allow-Origin")).containsExactly(ALLOWED_ORIGIN);
        assertThat(resp.headers().firstValue("Access-Control-Expose-Headers").orElse("")).contains("X-Request-Id");
    }

    // ---------- health ----------

    @Test
    void healthAndProbesAreUp() {
        for (String path : List.of("/actuator/health", "/actuator/health/readiness", "/actuator/health/liveness")) {
            HttpResponse<String> resp = http.get(path);
            assertThat(resp.statusCode()).as(path).isEqualTo(200);
            assertThat(JSON.readTree(resp.body()).path("status").asString()).as(path).isEqualTo("UP");
        }
    }
}
