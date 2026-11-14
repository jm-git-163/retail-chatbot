package com.moa.retail.chat.domain;

import java.time.OffsetDateTime;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.Immutable;

/**
 * chat.feedback (V1__init.sql) — 읽기 전용 매핑. 저장은 FeedbackService 의
 * `INSERT … ON CONFLICT (message_id) DO UPDATE`(데이터 설계서 F6)로 한다.
 */
@Entity
@Immutable
@Table(schema = "chat", name = "feedback")
public class FeedbackEntity {

	@Id
	private UUID id;

	@Column(name = "message_id", nullable = false)
	private UUID messageId;

	@Column(nullable = false, length = 4)
	private String rating;

	@Column(name = "created_at", nullable = false)
	private OffsetDateTime createdAt;

	@Column(name = "updated_at", nullable = false)
	private OffsetDateTime updatedAt;

	protected FeedbackEntity() {
	}

	public UUID getId() {
		return this.id;
	}

	public UUID getMessageId() {
		return this.messageId;
	}

	public String getRating() {
		return this.rating;
	}

	public OffsetDateTime getCreatedAt() {
		return this.createdAt;
	}

	public OffsetDateTime getUpdatedAt() {
		return this.updatedAt;
	}

}
