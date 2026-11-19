package com.moa.retail.catalog.logging;

import java.time.Instant;

import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.IThrowableProxy;
import ch.qos.logback.classic.spi.ThrowableProxyUtil;

import org.springframework.boot.json.JsonWriter;
import org.springframework.boot.logging.structured.StructuredLogFormatter;
import org.springframework.core.env.Environment;

/**
 * JSON 한 줄 로그. 필드는 아키텍처설계서 §8 로그 절: ts·level·service·requestId·msg (+ logger·thread·error).
 * requestId 는 {@link com.moa.retail.catalog.web.RequestIdFilter} 가 MDC 에 넣은 값이다.
 * 등록: logging.structured.format.console=이 클래스 (Spring Boot 구조화 로그의 사용자 정의 포매터).
 */
public class JsonLogFormatter implements StructuredLogFormatter<ILoggingEvent> {

	public static final String MDC_REQUEST_ID = "requestId";

	private final JsonWriter<ILoggingEvent> writer;

	public JsonLogFormatter(Environment environment) {
		String service = environment.getProperty("spring.application.name", "catalog-service");
		this.writer = JsonWriter.<ILoggingEvent>of((members) -> {
			members.add("ts", (ILoggingEvent e) -> Instant.ofEpochMilli(e.getTimeStamp()).toString());
			members.add("level", (ILoggingEvent e) -> e.getLevel().toString());
			members.add("service", (ILoggingEvent e) -> service);
			members.add("requestId", (ILoggingEvent e) -> e.getMDCPropertyMap().get(MDC_REQUEST_ID)).whenNotNull();
			members.add("logger", (ILoggingEvent e) -> e.getLoggerName());
			members.add("thread", (ILoggingEvent e) -> e.getThreadName());
			members.add("msg", (ILoggingEvent e) -> e.getFormattedMessage());
			members.add("error", (ILoggingEvent e) -> stackTrace(e.getThrowableProxy())).whenNotNull();
		}).withNewLineAtEnd();
	}

	private static String stackTrace(IThrowableProxy proxy) {
		return (proxy != null) ? ThrowableProxyUtil.asString(proxy) : null;
	}

	@Override
	public String format(ILoggingEvent event) {
		return this.writer.writeToString(event);
	}

}
