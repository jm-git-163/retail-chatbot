package com.moa.retail.catalog.api;

import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import com.moa.retail.catalog.api.dto.Problem;
import com.moa.retail.catalog.api.dto.Promotion;
import com.moa.retail.catalog.api.dto.PromotionPage;
import com.moa.retail.catalog.config.ClockConfig;
import com.moa.retail.catalog.service.CatalogQueryService;
import com.moa.retail.catalog.web.ApiException;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.tags.Tag;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@Tag(name = "promotions", description = "프로모션")
public class PromotionController {

	private final CatalogQueryService service;

	public PromotionController(CatalogQueryService service) {
		this.service = service;
	}

	@GetMapping("/api/catalog/promotions")
	@Operation(operationId = "listPromotions", summary = "진행 중 프로모션 조회(AC-FR04-1·2, AC-FR05-1, AC-FR06-1·3)",
			description = "activeAt(기본 = 현재 시각, KST) 기준으로 시작일 00:00 ≤ activeAt ≤ 종료일 23:59:59 인 프로모션만 반환한다.")
	@ApiResponse(responseCode = "200", description = "프로모션 목록(페이지)")
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public PromotionPage listPromotions(@RequestParam(name = "productId", required = false) String productId,
			@RequestParam(name = "categoryId", required = false) String categoryId,
			@Parameter(schema = @Schema(type = "string", allowableValues = { "online", "store", "all" }))
			@RequestParam(name = "channel", required = false) String channel,
			@Parameter(schema = @Schema(type = "string", format = "date-time"))
			@RequestParam(name = "activeAt", required = false) String activeAt,
			@RequestParam(name = "page", defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", defaultValue = "20") @Min(1) @Max(100) int size) {
		return this.service.listPromotions(productId, categoryId, channel, parseActiveAt(activeAt), page, size);
	}

	@GetMapping("/api/catalog/promotions/{promotionId}")
	@Operation(operationId = "getPromotion", summary = "프로모션 상세(종료 여부 포함, AC-FR05-2)")
	@ApiResponse(responseCode = "200", description = "프로모션")
	@ApiResponse(responseCode = "404", description = "대상 없음",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public Promotion getPromotion(@PathVariable("promotionId") String promotionId) {
		return this.service.getPromotion(promotionId);
	}

	/**
	 * date-time(RFC 3339, 오프셋 포함)을 받는다. 쿼리 문자열에서 '+' 를 인코딩하지 않으면 공백으로 디코딩되므로 공백을 '+' 로 되돌린다.
	 * 오프셋이 없으면 KST 로 본다(데이터설계서 D-5: 판정은 항상 KST 날짜).
	 */
	static OffsetDateTime parseActiveAt(String raw) {
		if (raw == null || raw.isBlank()) {
			return null;
		}
		String value = raw.trim().replace(' ', '+');
		try {
			return OffsetDateTime.parse(value);
		}
		catch (DateTimeParseException ex) {
			try {
				return LocalDateTime.parse(value).atZone(ClockConfig.KST).toOffsetDateTime();
			}
			catch (DateTimeParseException ex2) {
				throw ApiException.badRequest("activeAt 은 date-time(예: 2026-11-14T12:00:00+09:00) 형식이어야 합니다");
			}
		}
	}

}
