package com.moa.retail.catalog.api;

import java.util.List;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import com.moa.retail.catalog.api.dto.Category;
import com.moa.retail.catalog.api.dto.PolicyDoc;
import com.moa.retail.catalog.api.dto.PolicyDocPage;
import com.moa.retail.catalog.api.dto.Problem;
import com.moa.retail.catalog.api.dto.StorePage;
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
@Tag(name = "reference", description = "카테고리·매장·정책 문서 메타")
public class ReferenceController {

	private final CatalogQueryService service;

	public ReferenceController(CatalogQueryService service) {
		this.service = service;
	}

	@GetMapping("/api/catalog/categories")
	@Operation(operationId = "listCategories", summary = "카테고리 목록")
	@ApiResponse(responseCode = "200", description = "카테고리")
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public List<Category> listCategories() {
		return this.service.listCategories();
	}

	@GetMapping("/api/catalog/stores")
	@Operation(operationId = "listStores", summary = "매장 목록")
	@ApiResponse(responseCode = "200", description = "매장 목록(페이지)")
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public StorePage listStores(
			@Parameter(description = "이 상품을 취급(STOCKS)하는 매장만") @RequestParam(name = "productId",
					required = false) String productId,
			@RequestParam(name = "page", defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", defaultValue = "20") @Min(1) @Max(100) int size) {
		return this.service.listStores(productId, page, size);
	}

	@GetMapping("/api/catalog/policies")
	@Operation(operationId = "listPolicyDocs", summary = "정책 문서·브랜드 가이드 메타 목록(FR-18)",
			description = "본문 검색은 retrieval-service(내부)가 담당한다. 여기서는 메타(제목·종류·유효일)만 반환한다.")
	@ApiResponse(responseCode = "200", description = "정책 문서 메타(페이지)")
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public PolicyDocPage listPolicyDocs(
			@Parameter(schema = @Schema(type = "string", allowableValues = { "policy", "brand_guide" }))
			@RequestParam(name = "docType", required = false) String docType,
			@RequestParam(name = "page", defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", defaultValue = "20") @Min(1) @Max(100) int size) {
		if (docType != null && !docType.isBlank() && !docType.equals("policy") && !docType.equals("brand_guide")) {
			throw ApiException.badRequest("docType 은 policy·brand_guide 중 하나여야 합니다");
		}
		return this.service.listPolicyDocs(docType, page, size);
	}

	@GetMapping("/api/catalog/policies/{docId}")
	@Operation(operationId = "getPolicyDoc", summary = "정책 문서 메타 상세")
	@ApiResponse(responseCode = "200", description = "정책 문서 메타")
	@ApiResponse(responseCode = "404", description = "대상 없음",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public PolicyDoc getPolicyDoc(@PathVariable("docId") String docId) {
		return this.service.getPolicyDoc(docId);
	}

}
