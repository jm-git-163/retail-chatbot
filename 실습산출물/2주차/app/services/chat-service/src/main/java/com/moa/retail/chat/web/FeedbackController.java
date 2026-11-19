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
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.service.FeedbackService;
import com.moa.retail.chat.web.dto.Feedback;
import com.moa.retail.chat.web.dto.FeedbackPage;
import com.moa.retail.chat.web.dto.FeedbackRequest;
import com.moa.retail.chat.web.dto.FeedbackStat;
import com.moa.retail.chat.web.dto.Intent;
import com.moa.retail.chat.web.dto.Problem;
import com.moa.retail.chat.web.dto.Rating;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

/** 응답 피드백(chat.yaml tag feedback). */
@RestController
@Tag(name = "feedback", description = "응답 피드백")
public class FeedbackController {

	private final FeedbackService feedbackService;

	public FeedbackController(FeedbackService feedbackService) {
		this.feedbackService = feedbackService;
	}

	@PostMapping(path = "/api/chat/feedback", consumes = MediaType.APPLICATION_JSON_VALUE,
			produces = MediaType.APPLICATION_JSON_VALUE)
	@ResponseStatus(HttpStatus.CREATED)
	@Operation(operationId = "createFeedback", summary = "응답에 👍/👎 를 남긴다(AC-FR16-1)")
	@ApiResponse(responseCode = "201", description = "저장됨",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Feedback.class)))
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	@ApiResponse(responseCode = "404", description = "대상 없음",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public Feedback createFeedback(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId,
			@Valid @RequestBody FeedbackRequest request) {
		return this.feedbackService.record(request.messageId(), request.rating());
	}

	@GetMapping(path = "/api/chat/feedback", produces = MediaType.APPLICATION_JSON_VALUE)
	@Operation(operationId = "listFeedback", summary = "피드백 목록 조회(SCR-04 피드백 관리)")
	@ApiResponse(responseCode = "200", description = "피드백 목록(최근순)",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = FeedbackPage.class)))
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public FeedbackPage listFeedback(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId,
			@RequestParam(name = "rating", required = false) Rating rating,
			@RequestParam(name = "intent", required = false) Intent intent,
			@RequestParam(name = "page", required = false, defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", required = false, defaultValue = "20") @Min(1) @Max(100) int size) {
		return this.feedbackService.list(rating, intent, page, size);
	}

	@GetMapping(path = "/api/chat/feedback/stats", produces = MediaType.APPLICATION_JSON_VALUE)
	@Operation(operationId = "getFeedbackStats", summary = "시나리오별 👍 비율(AC-FR16-2)")
	@ApiResponse(responseCode = "200", description = "시나리오별 집계",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					array = @ArraySchema(schema = @Schema(implementation = FeedbackStat.class))))
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = MediaType.APPLICATION_JSON_VALUE,
					schema = @Schema(implementation = Problem.class)))
	public List<FeedbackStat> getFeedbackStats(
			@Parameter(in = ParameterIn.HEADER, name = RequestIdFilter.HEADER,
					description = "없으면 api-gateway가 생성한다(NFR-05)") @RequestHeader(
							name = RequestIdFilter.HEADER, required = false) String xRequestId) {
		return this.feedbackService.stats();
	}

}
