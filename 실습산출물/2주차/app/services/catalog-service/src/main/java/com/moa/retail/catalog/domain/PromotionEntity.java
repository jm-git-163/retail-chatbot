package com.moa.retail.catalog.domain;

import java.time.LocalDate;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "promotion")
public class PromotionEntity {

	@Id
	private String id;

	private String name;

	@Column(name = "discount_type")
	private String discountType;

	@Column(name = "discount_value")
	private Integer discountValue;

	/** 시작일 00:00 KST 부터. */
	@Column(name = "starts_on")
	private LocalDate startsOn;

	/** 종료일 23:59:59 KST 까지. */
	@Column(name = "ends_on")
	private LocalDate endsOn;

	private String channel;

	private Boolean stackable;

	private String conditions;

	protected PromotionEntity() {
	}

	public String getId() {
		return this.id;
	}

	public String getName() {
		return this.name;
	}

	public String getDiscountType() {
		return this.discountType;
	}

	public Integer getDiscountValue() {
		return this.discountValue;
	}

	public LocalDate getStartsOn() {
		return this.startsOn;
	}

	public LocalDate getEndsOn() {
		return this.endsOn;
	}

	public String getChannel() {
		return this.channel;
	}

	public Boolean getStackable() {
		return this.stackable;
	}

	public String getConditions() {
		return this.conditions;
	}

}
