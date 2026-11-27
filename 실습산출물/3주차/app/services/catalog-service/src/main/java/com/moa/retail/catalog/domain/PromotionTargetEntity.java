package com.moa.retail.catalog.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

/** catalog.promotion_product — 상품 또는 카테고리 중 정확히 하나가 대상. 읽기 전용(쓰기는 시드 적재가 JDBC 로 한다). */
@Entity
@Table(name = "promotion_product")
public class PromotionTargetEntity {

	@Id
	private Long id;

	@Column(name = "promotion_id")
	private String promotionId;

	@Column(name = "product_id")
	private String productId;

	@Column(name = "category_id")
	private String categoryId;

	protected PromotionTargetEntity() {
	}

	public Long getId() {
		return this.id;
	}

	public String getPromotionId() {
		return this.promotionId;
	}

	public String getProductId() {
		return this.productId;
	}

	public String getCategoryId() {
		return this.categoryId;
	}

}
