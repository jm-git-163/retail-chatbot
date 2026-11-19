package com.moa.retail.catalog.domain;

import java.time.LocalDate;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "policy_doc")
public class PolicyDocEntity {

	@Id
	private String id;

	private String title;

	@Column(name = "doc_type")
	private String docType;

	@Column(name = "valid_from")
	private LocalDate validFrom;

	private String source;

	@Column(name = "clause_count")
	private Integer clauseCount;

	@JdbcTypeCode(SqlTypes.ARRAY)
	@Column(columnDefinition = "text[]")
	private String[] tags;

	protected PolicyDocEntity() {
	}

	public String getId() {
		return this.id;
	}

	public String getTitle() {
		return this.title;
	}

	public String getDocType() {
		return this.docType;
	}

	public LocalDate getValidFrom() {
		return this.validFrom;
	}

	public String getSource() {
		return this.source;
	}

	public Integer getClauseCount() {
		return this.clauseCount;
	}

	public String[] getTags() {
		return this.tags;
	}

}
