package com.moa.retail.gateway.requestid;

import io.micrometer.context.ThreadLocalAccessor;
import org.slf4j.MDC;

/**
 * Reactor 컨텍스트의 {@code requestId} 키와 SLF4J MDC 의 {@code requestId} 를 잇는다.
 * Micrometer context-propagation 의 ThreadLocalAccessor 계약을 따른다.
 * spring.reactor.context-propagation=auto(Hooks.enableAutomaticContextPropagation) 일 때
 * Reactor 가 연산자 신호 처리 전후로 이 접근자로 MDC 값을 복원·정리한다.
 */
public final class RequestIdThreadLocalAccessor implements ThreadLocalAccessor<String> {

    /** Reactor Context 키(MDC 키와 같은 이름). */
    public static final String KEY = RequestIds.MDC_KEY;

    @Override
    public Object key() {
        return KEY;
    }

    @Override
    public String getValue() {
        return MDC.get(RequestIds.MDC_KEY);
    }

    @Override
    public void setValue(String value) {
        MDC.put(RequestIds.MDC_KEY, value);
    }

    @Override
    public void setValue() {
        MDC.remove(RequestIds.MDC_KEY);
    }
}
