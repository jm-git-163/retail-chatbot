package com.moa.retail.catalog.web;

import java.io.IOException;
import java.util.UUID;
import java.util.regex.Pattern;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import com.moa.retail.catalog.logging.JsonLogFormatter;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;

import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 요청 ID(아키텍처설계서 §3 요청 ID): 게이트웨이가 보낸 X-Request-Id 를 MDC·응답 헤더에 넣고, 없으면 UUID 를 만든다.
 * 로그 주입을 막기 위해 허용 문자·길이를 벗어난 값은 버리고 새로 만든다.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestIdFilter extends OncePerRequestFilter {

	public static final String HEADER = "X-Request-Id";

	public static final String ATTRIBUTE = RequestIdFilter.class.getName() + ".requestId";

	/** 서비스 공통 정책: 1~64자 [A-Za-z0-9._:-], 아니면 새 UUID(chat-service DDL request_id VARCHAR(64) 와 맞춤). */
	private static final Pattern ALLOWED = Pattern.compile("[A-Za-z0-9._:-]{1,64}");

	private static final Logger log = LoggerFactory.getLogger(RequestIdFilter.class);

	@Override
	protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
			throws ServletException, IOException {
		String requestId = resolve(request.getHeader(HEADER));
		request.setAttribute(ATTRIBUTE, requestId);
		response.setHeader(HEADER, requestId);
		MDC.put(JsonLogFormatter.MDC_REQUEST_ID, requestId);
		long started = System.nanoTime();
		try {
			chain.doFilter(request, response);
		}
		finally {
			// 요청당 1줄 접근 로그(requestId 포함). 프로브 경로(/actuator)는 남기지 않는다
			if (!request.getRequestURI().startsWith("/actuator")) {
				log.info("request method={} path={} status={} latency_ms={}", request.getMethod(),
						request.getRequestURI(), response.getStatus(), (System.nanoTime() - started) / 1_000_000);
			}
			MDC.remove(JsonLogFormatter.MDC_REQUEST_ID);
		}
	}

	static String resolve(String incoming) {
		if (incoming != null && ALLOWED.matcher(incoming).matches()) {
			return incoming;
		}
		return UUID.randomUUID().toString();
	}

	public static String current(HttpServletRequest request) {
		Object value = request.getAttribute(ATTRIBUTE);
		return (value != null) ? value.toString() : MDC.get(JsonLogFormatter.MDC_REQUEST_ID);
	}

}
