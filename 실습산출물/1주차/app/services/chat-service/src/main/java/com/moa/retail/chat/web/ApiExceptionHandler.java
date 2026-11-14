package com.moa.retail.chat.web;

import java.util.stream.Collectors;

import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.web.dto.Problem;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.HttpMediaTypeNotSupportedException;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.context.request.async.AsyncRequestNotUsableException;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.servlet.resource.NoResourceFoundException;

/** 모든 오류 응답을 계약 Problem {code, message, request_id} 로 만든다. */
@RestControllerAdvice
public class ApiExceptionHandler {

	private static final Logger log = LoggerFactory.getLogger(ApiExceptionHandler.class);

	@ExceptionHandler(ApiException.class)
	ResponseEntity<Problem> api(ApiException ex, HttpServletRequest request) {
		return problem(ex.getStatus(), ex.getCode(), ex.getMessage(), request);
	}

	@ExceptionHandler(MethodArgumentNotValidException.class)
	ResponseEntity<Problem> invalidBody(MethodArgumentNotValidException ex, HttpServletRequest request) {
		String message = ex.getBindingResult()
			.getFieldErrors()
			.stream()
			.map((e) -> e.getField() + ": " + e.getDefaultMessage())
			.sorted()
			.collect(Collectors.joining("; "));
		return problem(HttpStatus.BAD_REQUEST, "BAD_REQUEST", message, request);
	}

	@ExceptionHandler(HandlerMethodValidationException.class)
	ResponseEntity<Problem> invalidParameter(HandlerMethodValidationException ex, HttpServletRequest request) {
		String message = ex.getParameterValidationResults()
			.stream()
			.map((r) -> r.getMethodParameter().getParameterName() + ": "
					+ r.getResolvableErrors().stream().map((e) -> e.getDefaultMessage()).collect(Collectors.joining(",")))
			.collect(Collectors.joining("; "));
		return problem(HttpStatus.BAD_REQUEST, "BAD_REQUEST", message, request);
	}

	@ExceptionHandler({ HttpMessageNotReadableException.class, MethodArgumentTypeMismatchException.class,
			MissingServletRequestParameterException.class })
	ResponseEntity<Problem> unreadable(Exception ex, HttpServletRequest request) {
		String message = (ex instanceof MethodArgumentTypeMismatchException mismatch)
				? mismatch.getName() + ": 허용되지 않는 값" : "요청 형식이 올바르지 않습니다";
		return problem(HttpStatus.BAD_REQUEST, "BAD_REQUEST", message, request);
	}

	@ExceptionHandler(HttpMediaTypeNotSupportedException.class)
	ResponseEntity<Problem> mediaType(HttpMediaTypeNotSupportedException ex, HttpServletRequest request) {
		return problem(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "BAD_REQUEST", "Content-Type 은 application/json 이어야 합니다",
				request);
	}

	@ExceptionHandler(HttpRequestMethodNotSupportedException.class)
	ResponseEntity<Problem> method(HttpRequestMethodNotSupportedException ex, HttpServletRequest request) {
		return problem(HttpStatus.METHOD_NOT_ALLOWED, "BAD_REQUEST", "허용되지 않는 메서드", request);
	}

	@ExceptionHandler(NoResourceFoundException.class)
	ResponseEntity<Problem> noResource(NoResourceFoundException ex, HttpServletRequest request) {
		return problem(HttpStatus.NOT_FOUND, "NOT_FOUND", "경로 없음", request);
	}

	/** 클라이언트가 스트림 도중 연결을 끊음 — 응답을 쓸 수 없으므로 아무것도 쓰지 않는다(하위 취소는 ChatStreamService). */
	@ExceptionHandler(AsyncRequestNotUsableException.class)
	void clientGone(AsyncRequestNotUsableException ex) {
		log.info("클라이언트 연결 끊김 — 응답 쓰기 중단");
	}

	@ExceptionHandler(Exception.class)
	ResponseEntity<Problem> internal(Exception ex, HttpServletRequest request) {
		log.error("처리하지 못한 오류: {}", ex.getClass().getName(), ex);
		return problem(HttpStatus.INTERNAL_SERVER_ERROR, "INTERNAL", "서버 오류", request);
	}

	private ResponseEntity<Problem> problem(HttpStatus status, String code, String message,
			HttpServletRequest request) {
		return ResponseEntity.status(status)
			.contentType(MediaType.APPLICATION_JSON)
			.body(new Problem(code, message, RequestIdFilter.current(request)));
	}

}
