package com.moa.retail.catalog.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "category")
public class CategoryEntity {

	@Id
	private String id;

	private String name;

	/** 상위 묶음(의류·리빙). 계약 Category 에 없어 API 로는 노출하지 않는다(데이터설계서 §8). */
	@Column(name = "group_name")
	private String groupName;

	@Column(name = "parent_id")
	private String parentId;

	protected CategoryEntity() {
	}

	public String getId() {
		return this.id;
	}

	public String getName() {
		return this.name;
	}

	public String getGroupName() {
		return this.groupName;
	}

	public String getParentId() {
		return this.parentId;
	}

}
