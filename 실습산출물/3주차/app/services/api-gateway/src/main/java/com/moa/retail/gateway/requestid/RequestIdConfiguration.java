package com.moa.retail.gateway.requestid;

import io.micrometer.context.ContextRegistry;
import org.springframework.context.annotation.Configuration;

/** requestId 용 ThreadLocalAccessor 를 전역 ContextRegistry 에 한 번 등록한다. */
@Configuration(proxyBeanMethods = false)
public class RequestIdConfiguration {

    static {
        ContextRegistry registry = ContextRegistry.getInstance();
        boolean registered = registry.getThreadLocalAccessors().stream()
                .anyMatch(a -> RequestIdThreadLocalAccessor.KEY.equals(a.key()));
        if (!registered) {
            registry.registerThreadLocalAccessor(new RequestIdThreadLocalAccessor());
        }
    }
}
