package com.moa.retail.gateway.requestid;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.http.server.reactive.ServerHttpResponse;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import org.springframework.web.server.WebFilter;
import org.springframework.web.server.WebFilterChain;
import reactor.core.publisher.Mono;
import reactor.core.publisher.SignalType;
import reactor.util.context.Context;

/**
 * 모든 요청(라우트·actuator·preflight)에 X-Request-Id 를 정한다.
 * <ol>
 *   <li>{@link RequestIds#resolve(String)} 규칙으로 값을 정한다(유효하면 유지, 아니면 새 UUID).</li>
 *   <li>하위 서비스로 가는 요청 헤더를 그 값 하나로 덮어쓴다.</li>
 *   <li>응답 커밋 직전에 응답 헤더를 그 값 하나로 덮어쓴다(하위 서비스가 다른 값을 보내도 게이트웨이 값이 이긴다).</li>
 *   <li>Reactor Context 에 {@code requestId} 로 넣어 하위 연산자 로그의 MDC 로 전파한다.</li>
 *   <li>요청이 끝나면 접근 로그 한 줄(JSON)을 남긴다.</li>
 * </ol>
 */
@Component
public class RequestIdWebFilter implements WebFilter, Ordered {

    public static final String ATTRIBUTE = RequestIdWebFilter.class.getName() + ".requestId";

    private static final Logger log = LoggerFactory.getLogger("api-gateway.access");

    @Override
    public int getOrder() {
        return Ordered.HIGHEST_PRECEDENCE;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, WebFilterChain chain) {
        String requestId = RequestIds.resolve(exchange.getRequest().getHeaders().getFirst(RequestIds.HEADER));

        ServerHttpRequest request = exchange.getRequest().mutate()
                .headers(h -> h.set(RequestIds.HEADER, requestId))
                .build();
        ServerWebExchange mutated = exchange.mutate().request(request).build();
        mutated.getAttributes().put(ATTRIBUTE, requestId);

        ServerHttpResponse response = mutated.getResponse();
        response.beforeCommit(() -> {
            response.getHeaders().set(RequestIds.HEADER, requestId);
            return Mono.empty();
        });

        long startNanos = System.nanoTime();
        return chain.filter(mutated)
                .doFinally(signal -> logAccess(mutated, requestId, signal, startNanos))
                .contextWrite(Context.of(RequestIdThreadLocalAccessor.KEY, requestId));
    }

    private static void logAccess(ServerWebExchange exchange, String requestId, SignalType signal, long startNanos) {
        long durationMs = (System.nanoTime() - startNanos) / 1_000_000;
        HttpStatusCode status = exchange.getResponse().getStatusCode();
        // doFinally 는 컨텍스트 복원 대상이 아닐 수 있어 MDC 를 명시적으로 넣고 뺀다.
        try (MDC.MDCCloseable ignored = MDC.putCloseable(RequestIds.MDC_KEY, requestId)) {
            log.info("request method={} path={} status={} durationMs={} signal={}",
                    exchange.getRequest().getMethod(),
                    exchange.getRequest().getPath().value(),
                    status != null ? status.value() : null,
                    durationMs,
                    signal);
        }
    }
}
