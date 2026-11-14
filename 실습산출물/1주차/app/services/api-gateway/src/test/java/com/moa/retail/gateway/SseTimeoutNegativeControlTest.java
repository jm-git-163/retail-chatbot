package com.moa.retail.gateway;

import com.moa.retail.gateway.support.StubUpstream;
import com.moa.retail.gateway.support.TestHttp;
import com.moa.retail.gateway.support.TestHttp.SseResult;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 음성 대조: chat-stream 라우트의 타임아웃 해제(-1)를 1000ms 로 바꾸면
 * GatewayRoutingTest#sseRouteIsNotCutByGlobalResponseTimeout 과 같은 스트림이 504 로 끊긴다.
 * = 그 테스트의 200 단언은 타임아웃이 걸려 있으면 실제로 실패하는 조건이다.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class SseTimeoutNegativeControlTest {

    static final StubUpstream CHAT = new StubUpstream("chat");

    @DynamicPropertySource
    static void props(DynamicPropertyRegistry r) {
        r.add("CHAT_SERVICE_URL", CHAT::baseUrl);
        r.add("CATALOG_SERVICE_URL", CHAT::baseUrl);
        r.add("GATEWAY_RESPONSE_TIMEOUT", () -> "1s");
        r.add("CHAT_STREAM_RESPONSE_TIMEOUT_MS", () -> "1000");
    }

    @Value("${local.server.port}")
    int port;

    @AfterAll
    static void tearDown() {
        CHAT.close();
    }

    @Test
    void sseRouteWithTimeoutIsCut() {
        SseResult r = new TestHttp(port).postSse(
                "/api/chat/stream?key=long&headerDelayMs=1200&gapMs=1200&count=3", "{\"message\":\"long\"}");

        assertThat(r.status()).isEqualTo(504);
        assertThat(r.data()).isEmpty();
    }
}
