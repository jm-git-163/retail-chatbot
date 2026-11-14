package com.moa.retail.catalog.domain;

import java.util.Set;
import java.util.TreeSet;

import jakarta.persistence.CollectionTable;
import jakarta.persistence.Column;
import jakarta.persistence.ElementCollection;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.Table;

@Entity
@Table(name = "store")
public class StoreEntity {

	@Id
	private String id;

	private String name;

	private String region;

	/** catalog.store_product — 취급 상품(재고 수량 아님). */
	@ElementCollection
	@CollectionTable(name = "store_product", joinColumns = @JoinColumn(name = "store_id"))
	@Column(name = "product_id")
	private Set<String> productIds = new TreeSet<>();

	protected StoreEntity() {
	}

	public String getId() {
		return this.id;
	}

	public String getName() {
		return this.name;
	}

	public String getRegion() {
		return this.region;
	}

	public Set<String> getProductIds() {
		return this.productIds;
	}

}
