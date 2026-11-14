package com.moa.retail.gateway;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.cloud.gateway.config.GlobalCorsProperties;
import org.springframework.cloud.gateway.config.HttpClientProperties;
import org.springframework.cloud.gateway.handler.predicate.PredicateDefinition;
import org.springframework.cloud.gateway.route.Route;
import org.springframework.cloud.gateway.route.RouteDefinition;
import org.springframework.cloud.gateway.route.RouteDefinitionLocator;
import org.springframework.cloud.gateway.route.RouteLocator;
import org.springframework.web.cors.CorsConfiguration;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 테스트용 덮어쓰기 없이 기본 설정(application.yml)으로 컨텍스트를 띄워 운영 기본값을 확인하고,
 * 실제 로드된 라우트를 build/contract/api-gateway-routes.json 에 덤프한다(통합 대조용).
 * 주의: 실행 환경에 CHAT_SERVICE_URL 등 환경 변수가 설정돼 있으면 그 값이 우선한다.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class DefaultConfigTest {

    static final Path DUMP = Path.of("build", "contract", "api-gateway-routes.json");

    @Autowired
    RouteLocator routeLocator;

    @Autowired
    RouteDefinitionLocator routeDefinitionLocator;

    @Autowired
    HttpClientProperties httpClientProperties;

    @Autowired
    GlobalCorsProperties globalCorsProperties;

    @Test
    void defaultTimeouts() {
        assertThat(httpClientProperties.getConnectTimeout()).isEqualTo(2000);
        assertThat(httpClientProperties.getResponseTimeout()).isEqualTo(Duration.ofSeconds(10));
    }

    @Test
    void defaultCors() {
        CorsConfiguration cors = globalCorsProperties.getCorsConfigurations().get("/**");
        assertThat(cors).isNotNull();
        assertThat(cors.getAllowedOrigins()).containsExactly("http://localhost:5173");
        assertThat(cors.getAllowedMethods()).containsExactlyInAnyOrder("GET", "POST");
        assertThat(cors.getAllowedHeaders()).containsExactlyInAnyOrder("Content-Type", "X-Request-Id");
    }

    @Test
    void defaultRoutesAndDump() throws IOException {
        List<Route> routes = routeLocator.getRoutes().collectList().block(Duration.ofSeconds(10));
        Map<String, RouteDefinition> defs = routeDefinitionLocator.getRouteDefinitions()
                .collectMap(RouteDefinition::getId, Function.identity()).block(Duration.ofSeconds(10));
        assertThat(routes).isNotNull();
        assertThat(defs).isNotNull();

        // 라우트 순서: chat-stream 이 chat 보다 먼저
        assertThat(routes).extracting(Route::getId).containsExactly("chat-stream", "chat", "catalog");

        Map<String, Route> byId = routes.stream().collect(Collectors.toMap(Route::getId, Function.identity()));
        assertThat(byId.get("chat-stream").getUri()).isEqualTo(URI.create("http://chat-service.app:8081"));
        assertThat(byId.get("chat").getUri()).isEqualTo(URI.create("http://chat-service.app:8081"));
        assertThat(byId.get("catalog").getUri()).isEqualTo(URI.create("http://catalog-service.app:8082"));
        assertThat(String.valueOf(byId.get("chat-stream").getMetadata().get("response-timeout"))).isEqualTo("-1");
        assertThat(byId.get("chat").getMetadata()).doesNotContainKey("response-timeout");
        assertThat(String.valueOf(byId.get("catalog").getMetadata().get("response-timeout"))).isEqualTo("5000");

        assertThat(argValues(defs.get("chat-stream"), "Path")).containsExactly("/api/chat/stream");
        assertThat(argValues(defs.get("chat-stream"), "Method")).containsExactly("POST");
        assertThat(argValues(defs.get("chat"), "Path")).containsExactly("/api/chat/**");
        assertThat(argValues(defs.get("chat"), "Method")).containsExactlyInAnyOrder("GET", "POST");
        assertThat(argValues(defs.get("catalog"), "Path")).containsExactly("/api/catalog/**");
        assertThat(argValues(defs.get("catalog"), "Method")).containsExactly("GET");

        writeDump(routes, defs);
        assertThat(DUMP).exists();
    }

    private static List<String> argValues(RouteDefinition def, String predicateName) {
        List<String> values = new ArrayList<>();
        for (PredicateDefinition p : def.getPredicates()) {
            if (p.getName().equals(predicateName)) {
                for (String v : p.getArgs().values()) {
                    for (String part : v.split(",")) {
                        values.add(part.trim());
                    }
                }
            }
        }
        return values;
    }

    private void writeDump(List<Route> routes, Map<String, RouteDefinition> defs) throws IOException {
        List<Map<String, Object>> routeList = new ArrayList<>();
        for (Route route : routes) {
            RouteDefinition def = defs.get(route.getId());
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("id", route.getId());
            m.put("order", route.getOrder());
            m.put("uri", route.getUri().toString());
            m.put("paths", def != null ? argValues(def, "Path") : List.of());
            m.put("methods", def != null ? argValues(def, "Method") : List.of());
            // toString 에 들어가는 람다 주소(실행마다 바뀜)는 대조 잡음이라 고정 문자열로 바꾼다
            m.put("predicate", route.getPredicate().toString()
                    .replaceAll("RouteDefinitionRouteLocator\\$\\$Lambda/0x[0-9a-f]+", "<always-true>"));
            List<Map<String, Object>> preds = new ArrayList<>();
            if (def != null) {
                for (PredicateDefinition p : def.getPredicates()) {
                    preds.add(Map.of("name", p.getName(), "args", new LinkedHashMap<>(p.getArgs())));
                }
            }
            m.put("predicateDefinitions", preds);
            m.put("metadata", new LinkedHashMap<>(route.getMetadata()));
            routeList.add(m);
        }
        CorsConfiguration cors = globalCorsProperties.getCorsConfigurations().get("/**");
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("service", "api-gateway");
        root.put("source", "RouteLocator.getRoutes() + RouteDefinitionLocator (DefaultConfigTest, application.yml 기본값)");
        root.put("httpclient", Map.of(
                "connectTimeoutMs", httpClientProperties.getConnectTimeout(),
                "responseTimeout", String.valueOf(httpClientProperties.getResponseTimeout())));
        if (cors != null) {
            Map<String, Object> c = new LinkedHashMap<>();
            c.put("allowedOrigins", cors.getAllowedOrigins());
            c.put("allowedMethods", cors.getAllowedMethods());
            c.put("allowedHeaders", cors.getAllowedHeaders());
            c.put("exposedHeaders", cors.getExposedHeaders());
            root.put("cors", c);
        }
        root.put("routes", routeList);

        Files.createDirectories(DUMP.getParent());
        String json = JsonMapper.builder().build().writerWithDefaultPrettyPrinter().writeValueAsString(root);
        // 줄 끝은 OS 와 무관하게 LF 로 고정
        Files.writeString(DUMP, json.replace("\r\n", "\n") + "\n", StandardCharsets.UTF_8);
    }
}
