package com.moa.retail.gateway.requestid;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.gateway.route.Route;
import org.springframework.cloud.gateway.support.ServerWebExchangeUtils;
import org.springframework.core.Ordered;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;

/**
 * 라우팅된 요청의 하위 응답 결과를 로그로 남긴다.
 * 여기서는 MDC 를 직접 넣지 않는다. Reactor Context 에서 MDC 로의 자동 전파가 동작해야 requestId 가 찍힌다
 * (GatewayRoutingTest#logsAreJsonWithRequestId 가 이것을 판정한다).
 */
@Component
public class UpstreamLogGlobalFilter implements GlobalFilter, Ordered {

    private static final Logger log = LoggerFactory.getLogger("api-gateway.upstream");

    @Override
    public int getOrder() {
        return Ordered.HIGHEST_PRECEDENCE;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        Route route = exchange.getAttribute(ServerWebExchangeUtils.GATEWAY_ROUTE_ATTR);
        String routeId = route != null ? route.getId() : null;
        return chain.filter(exchange)
                .doOnSuccess(v -> log.info("upstream completed route={} status={}",
                        routeId, exchange.getResponse().getStatusCode()))
                .doOnError(e -> log.warn("upstream failed route={} error={}",
                        routeId, e.getClass().getSimpleName()));
    }
}
