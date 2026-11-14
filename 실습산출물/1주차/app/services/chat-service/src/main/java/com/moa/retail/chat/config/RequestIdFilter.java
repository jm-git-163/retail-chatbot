package com.moa.retail.chat.config;

import java.io.IOException;
import java.util.UUID;
import java.util.regex.Pattern;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 요청 ID(NFR-05, 설계서 §3.3). `X-Request-Id` 가 없거나 형식이 맞지 않으면 UUID를 만든다.
 * MDC `requestId` 로 JSON 로그에 남기고, 응답 헤더와 요청 속성에 넣어 하위 호출에 전파한다.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestIdFilter extends OncePerRequestFilter {

	public static final String HEADER = "X-Request-Id";

	public static final String MDC_KEY = "requestId";

	public static final String ATTRIBUTE = RequestIdFilter.class.getName() + ".requestId";

	/** DDL message.request_id VARCHAR(64) 와 로그 주입 방지를 위해 길이·문자를 제한한다. */
	private static final Pattern VALID = Pattern.compile("[A-Za-z0-9._:-]{1,64}");

	@Override
	protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
			throws ServletException, IOException {
		String requestId = request.getHeader(HEADER);
		if (requestId == null || !VALID.matcher(requestId).matches()) {
			requestId = UUID.randomUUID().toString();
		}
		request.setAttribute(ATTRIBUTE, requestId);
		response.setHeader(HEADER, requestId);
		MDC.put(MDC_KEY, requestId);
		try {
			chain.doFilter(request, response);
		}
		finally {
			MDC.remove(MDC_KEY);
		}
	}

	public static String current(HttpServletRequest request) {
		Object value = request.getAttribute(ATTRIBUTE);
		return (value != null) ? value.toString() : UUID.randomUUID().toString();
	}

}
