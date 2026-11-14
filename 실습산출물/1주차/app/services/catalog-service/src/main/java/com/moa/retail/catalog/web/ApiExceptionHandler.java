package com.moa.retail.catalog.web;

import java.util.stream.Collectors;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.ConstraintViolationException;

import com.moa.retail.catalog.api.dto.Problem;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import org.springframework.context.MessageSourceResolvable;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.servlet.resource.NoResourceFoundException;

/** 모든 오류를 계약 Problem {code, message, request_id} 로 돌려준다. */
@RestControllerAdvice
public class ApiExceptionHandler {

	private static final Logger log = LoggerFactory.getLogger(ApiExceptionHandler.class);

	@ExceptionHandler(ApiException.class)
	ResponseEntity<Problem> api(ApiException ex, HttpServletRequest request) {
		return problem(ex.getStatus(), ex.getCode(), ex.getMessage(), request);
	}

	@ExceptionHandler(MethodArgumentTypeMismatchException.class)
	ResponseEntity<Problem> typeMismatch(MethodArgumentTypeMismatchException ex, HttpServletRequest request) {
		return badRequest("파라미터 '" + ex.getName() + "' 형식이 잘못되었습니다", request);
	}

	@ExceptionHandler(HandlerMethodValidationException.class)
	ResponseEntity<Problem> methodValidation(HandlerMethodValidationException ex, HttpServletRequest request) {
		String detail = ex.getParameterValidationResults()
			.stream()
			.map((r) -> r.getMethodParameter().getParameterName() + ": " + r.getResolvableErrors()
				.stream()
				.map(MessageSourceResolvable::getDefaultMessage)
				.collect(Collectors.joining(", ")))
			.collect(Collectors.joining("; "));
		return badRequest("파라미터 검증 실패 — " + detail, request);
	}

	@ExceptionHandler(ConstraintViolationException.class)
	ResponseEntity<Problem> constraint(ConstraintViolationException ex, HttpServletRequest request) {
		return badRequest("파라미터 검증 실패 — " + ex.getMessage(), request);
	}

	@ExceptionHandler(MissingServletRequestParameterException.class)
	ResponseEntity<Problem> missing(MissingServletRequestParameterException ex, HttpServletRequest request) {
		return badRequest("필수 파라미터 '" + ex.getParameterName() + "' 가 없습니다", request);
	}

	@ExceptionHandler(NoResourceFoundException.class)
	ResponseEntity<Problem> noResource(NoResourceFoundException ex, HttpServletRequest request) {
		return problem(HttpStatus.NOT_FOUND, "NOT_FOUND", "경로가 없습니다", request);
	}

	@ExceptionHandler(HttpRequestMethodNotSupportedException.class)
	ResponseEntity<Problem> method(HttpRequestMethodNotSupportedException ex, HttpServletRequest request) {
		return problem(HttpStatus.METHOD_NOT_ALLOWED, "METHOD_NOT_ALLOWED", "읽기 전용 API 입니다(GET 만 허용)", request);
	}

	@ExceptionHandler(Exception.class)
	ResponseEntity<Problem> unexpected(Exception ex, HttpServletRequest request) {
		log.error("처리하지 못한 오류", ex);
		return problem(HttpStatus.INTERNAL_SERVER_ERROR, "INTERNAL", "내부 오류", request);
	}

	private ResponseEntity<Problem> badRequest(String message, HttpServletRequest request) {
		return problem(HttpStatus.BAD_REQUEST, "BAD_REQUEST", message, request);
	}

	private ResponseEntity<Problem> problem(HttpStatus status, String code, String message,
			HttpServletRequest request) {
		return ResponseEntity.status(status)
			.contentType(MediaType.APPLICATION_JSON)
			.body(new Problem(code, message, RequestIdFilter.current(request)));
	}

}
