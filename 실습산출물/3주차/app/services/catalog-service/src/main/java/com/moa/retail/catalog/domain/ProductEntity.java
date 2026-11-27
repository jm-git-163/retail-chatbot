package com.moa.retail.catalog.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "product")
public class ProductEntity {

	@Id
	private String id;

	private String name;

	@Column(columnDefinition = "text")
	private String description;

	private Integer price;

	@Column(name = "category_id")
	private String categoryId;

	@Column(name = "brand_id")
	private String brandId;

	/** 표시용 원문(예: '린넨 55%·면 45%'). */
	private String material;

	/** 정규화 소재 — 소재 조건 검색은 이 컬럼(GIN, 데이터설계서 F8). */
	@JdbcTypeCode(SqlTypes.ARRAY)
	@Column(columnDefinition = "text[]")
	private String[] materials;

	@JdbcTypeCode(SqlTypes.ARRAY)
	@Column(columnDefinition = "text[]")
	private String[] colors;

	@JdbcTypeCode(SqlTypes.ARRAY)
	@Column(columnDefinition = "text[]")
	private String[] tags;

	@Column(name = "image_url")
	private String imageUrl;

	protected ProductEntity() {
	}

	public String getId() {
		return this.id;
	}

	public String getName() {
		return this.name;
	}

	public String getDescription() {
		return this.description;
	}

	public Integer getPrice() {
		return this.price;
	}

	public String getCategoryId() {
		return this.categoryId;
	}

	public String getBrandId() {
		return this.brandId;
	}

	public String getMaterial() {
		return this.material;
	}

	public String[] getMaterials() {
		return this.materials;
	}

	public String[] getColors() {
		return this.colors;
	}

	public String[] getTags() {
		return this.tags;
	}

	public String getImageUrl() {
		return this.imageUrl;
	}

}
