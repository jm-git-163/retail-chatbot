package com.moa.retail.catalog.api;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;

import com.moa.retail.catalog.api.dto.Problem;
import com.moa.retail.catalog.api.dto.Product;
import com.moa.retail.catalog.api.dto.ProductPage;
import com.moa.retail.catalog.service.CatalogQueryService;
import com.moa.retail.catalog.service.CatalogQueryService.ProductCriteria;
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
@Tag(name = "products", description = "상품")
public class ProductController {

	private final CatalogQueryService service;

	public ProductController(CatalogQueryService service) {
		this.service = service;
	}

	@GetMapping("/api/catalog/products")
	@Operation(operationId = "searchProducts", summary = "조건으로 상품 검색(AC-FR01-1)")
	@ApiResponse(responseCode = "200", description = "상품 목록(페이지)")
	@ApiResponse(responseCode = "400", description = "잘못된 요청",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public ProductPage searchProducts(
			@Parameter(description = "키워드(상품명·설명)") @RequestParam(name = "q", required = false) String q,
			@Parameter(description = "카테고리 ID(이름 → ID 변환은 GET /api/catalog/categories)")
			@RequestParam(name = "categoryId", required = false) String categoryId,
			@RequestParam(name = "material", required = false) String material,
			@RequestParam(name = "color", required = false) String color,
			@Parameter(description = "원, 이하") @RequestParam(name = "maxPrice", required = false) @Min(0) Integer maxPrice,
			@RequestParam(name = "minPrice", required = false) @Min(0) Integer minPrice,
			@RequestParam(name = "page", defaultValue = "0") @Min(0) int page,
			@RequestParam(name = "size", defaultValue = "20") @Min(1) @Max(100) int size) {
		if (minPrice != null && maxPrice != null && minPrice > maxPrice) {
			throw ApiException.badRequest("minPrice 가 maxPrice 보다 큽니다");
		}
		return this.service.searchProducts(new ProductCriteria(q, categoryId, material, color, minPrice, maxPrice),
				page, size);
	}

	@GetMapping("/api/catalog/products/{productId}")
	@Operation(operationId = "getProduct", summary = "상품 상세")
	@ApiResponse(responseCode = "200", description = "상품")
	@ApiResponse(responseCode = "404", description = "대상 없음",
			content = @Content(mediaType = "application/json", schema = @Schema(implementation = Problem.class)))
	public Product getProduct(@PathVariable("productId") String productId) {
		return this.service.getProduct(productId);
	}

}
