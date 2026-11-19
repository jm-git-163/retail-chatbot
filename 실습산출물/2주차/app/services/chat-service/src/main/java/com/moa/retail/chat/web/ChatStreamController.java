package com.moa.retail.chat.web;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.enums.ParameterIn;
import io.swagger.v3.oas.annotations.headers.Header;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import reactor.core.publisher.Flux;

import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.service.ChatHistoryService;
import com.moa.retail.chat.service.ChatHistoryService.Turn;
import com.moa.retail.chat.stream.AgentRequest;
import com.moa.retail.chat.stream.ChatStreamService;
import com.moa.retail.chat.title.TitleService;
import com.moa.retail.chat.web.dto.ChatRequest;
import com.moa.retail.chat.web.dto.Problem;

import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/** POST /api/chat/stream (chat.yaml operationId streamChat). */
@RestController
@Tag(name = "stream", description = "답변 스트리밍")
public class ChatStreamController {

	private static final Logger log = LoggerFactory.getLogger(ChatStreamController.class);

	private final ChatHistoryService history;

	private final ChatStreamService streamService;

	private final TitleService titleService;

	public ChatStreamController(ChatHistoryService history, ChatStreamService streamService,
			TitleService titleService) {
		this.history = history;
		this.streamService = streamService;
		this.titleService = titleService;
	}

	/**
	 * produces 를 지정하지 않는다 — 검증 오류(400 Problem JSON)를 같은 매핑에서 돌려주기 위해서다.
	 * 반환 원소가 ServerSentEvent 이므로 Spring MVC 가 text/event-stream 으로 쓴다.
	 */
	@PostMapping(path = "/api/chat/stream", consumes = MediaType.APPLICATION_JSON_VALUE)
	@Operation(operationId = "streamChat", summary = "메시지를 보내고 답변을 SSE로 받는다")
	@ApiResponse(responseCode = "200", description = "SSE 스트림",
			headers = @Header(name = RequestIdFilter.HEADER, description = "요청 추적 ID",
					schema = @Schema(type = "string")),
			content = @Content(mediaType = MediaType.TEXT_EVENT_STREAM_VALUE,
					schema = @Schema(type = "string", description = "SSE 프레임(id·event·data). data 형식은 StreamEvent.")))
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	@ApiResponse(responseCode = "500", description = "서버 오류(스트림 시작 전)",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public Flux<ServerSentEvent<String>> stream(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId,
			@Valid @RequestBody ChatRequest request, HttpServletRequest servletRequest,
			HttpServletResponse servletResponse) {
		String requestId = RequestIdFilter.current(servletRequest);
		Turn turn = this.history.startTurn(request, requestId);
		log.info("스트림 시작 conversation={} new={} pii_masked={} history={}", turn.conversationId(),
				turn.newConversation(), turn.piiMasked(), turn.history().size());
		if (turn.newConversation()) {
			// 커밋된 뒤 비동기 실행 — 스트림을 막지 않는다.
			this.titleService.generateAsync(turn.conversationId(), turn.maskedMessage(), requestId);
		}
		servletResponse.setHeader("Cache-Control", "no-cache");
		servletResponse.setHeader("X-Accel-Buffering", "no");
		servletResponse.setContentType(MediaType.TEXT_EVENT_STREAM_VALUE + ";charset=UTF-8");
		AgentRequest agentRequest = new AgentRequest(turn.conversationId().toString(), turn.maskedMessage(),
				request.userType().name(), request.channel(), request.tone(), request.length(), turn.piiMasked(),
				turn.history());
		return this.streamService.relay(turn.conversationId(), agentRequest, requestId);
	}

}
