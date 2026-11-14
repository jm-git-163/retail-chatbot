package com.moa.retail.chat.web;

import java.util.List;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.enums.ParameterIn;
import io.swagger.v3.oas.annotations.media.ArraySchema;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.service.ChatHistoryService;
import com.moa.retail.chat.web.dto.ConversationPage;
import com.moa.retail.chat.web.dto.Message;
import com.moa.retail.chat.web.dto.Problem;

import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** 대화 이력(chat.yaml tag conversations). */
@RestController
@Tag(name = "conversations", description = "대화 이력")
public class ConversationController {

	private final ChatHistoryService history;

	public ConversationController(ChatHistoryService history) {
		this.history = history;
	}

	@GetMapping(path = "/api/chat/conversations", produces = MediaType.APPLICATION_JSON_VALUE)
	@Operation(operationId = "listConversations", summary = "대화 목록(최근순)")
	@ApiResponse(responseCode = "200", description = "대화 목록",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = ConversationPage.class)))
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public ConversationPage listConversations(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId,
			@RequestParam(name = "page", required = false, defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", required = false, defaultValue = "20") @Min(1) @Max(100) int size) {
		return this.history.listConversations(page, size);
	}

	@GetMapping(path = "/api/chat/conversations/{conversationId}/messages",
			produces = MediaType.APPLICATION_JSON_VALUE)
	@Operation(operationId = "listMessages", summary = "한 대화의 메시지를 시간순으로 조회(AC-FR15-2)")
	@ApiResponse(responseCode = "200", description = "메시지 목록(시간 오름차순)",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					array = @ArraySchema(schema = @Schema(implementation = Message.class))))
	@ApiResponse(responseCode = "404", description = "대상 없음",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public List<Message> listMessages(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId,
			@PathVariable("conversationId") String conversationId) {
		return this.history.listMessages(conversationId);
	}

}
