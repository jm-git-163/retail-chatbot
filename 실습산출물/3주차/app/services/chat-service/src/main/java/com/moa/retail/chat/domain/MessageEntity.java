package com.moa.retail.chat.domain;

import java.time.OffsetDateTime;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/**
 * chat.message (V1__init.sql). seq 는 DB IDENTITY(GENERATED ALWAYS)라 쓰지 않는다.
 * JSONB 컬럼(citations·variants·usage)은 JSON 문자열 그대로 저장한다.
 */
@Entity
@Table(schema = "chat", name = "message")
public class MessageEntity {

	@Id
	@GeneratedValue(strategy = GenerationType.UUID)
	private UUID id;

	@Column(insertable = false, updatable = false)
	private Long seq;

	@Column(name = "conversation_id", nullable = false)
	private UUID conversationId;

	@Column(nullable = false, length = 10)
	private String role;

	@Column(nullable = false, columnDefinition = "text")
	private String content;

	@Column(length = 20)
	private String intent;

	@JdbcTypeCode(SqlTypes.JSON)
	@Column(nullable = false)
	private String citations = "[]";

	@JdbcTypeCode(SqlTypes.JSON)
	private String variants;

	@Column(name = "needs_check", nullable = false)
	private boolean needsCheck;

	@Column(name = "pii_masked", nullable = false)
	private boolean piiMasked;

	@JdbcTypeCode(SqlTypes.JSON)
	private String usage;

	@Column(name = "request_id", length = 64)
	private String requestId;

	@Column(name = "created_at", nullable = false)
	private OffsetDateTime createdAt;

	protected MessageEntity() {
	}

	public static MessageEntity user(UUID conversationId, String maskedContent, boolean piiMasked, String requestId,
			OffsetDateTime now) {
		MessageEntity m = new MessageEntity();
		m.conversationId = conversationId;
		m.role = "user";
		m.content = maskedContent;
		m.piiMasked = piiMasked;
		m.requestId = requestId;
		m.createdAt = now;
		return m;
	}

	public static MessageEntity assistant(UUID conversationId, String content, String intent, String citationsJson,
			String variantsJson, boolean needsCheck, boolean piiMasked, String usageJson, String requestId,
			OffsetDateTime now) {
		MessageEntity m = new MessageEntity();
		m.conversationId = conversationId;
		m.role = "assistant";
		m.content = content;
		m.intent = intent;
		m.citations = (citationsJson != null) ? citationsJson : "[]";
		m.variants = variantsJson;
		m.needsCheck = needsCheck;
		m.piiMasked = piiMasked;
		m.usage = usageJson;
		m.requestId = requestId;
		m.createdAt = now;
		return m;
	}

	public UUID getId() {
		return this.id;
	}

	public Long getSeq() {
		return this.seq;
	}

	public UUID getConversationId() {
		return this.conversationId;
	}

	public String getRole() {
		return this.role;
	}

	public String getContent() {
		return this.content;
	}

	public String getIntent() {
		return this.intent;
	}

	public String getCitations() {
		return this.citations;
	}

	public String getVariants() {
		return this.variants;
	}

	public boolean isNeedsCheck() {
		return this.needsCheck;
	}

	public boolean isPiiMasked() {
		return this.piiMasked;
	}

	public String getUsage() {
		return this.usage;
	}

	public String getRequestId() {
		return this.requestId;
	}

	public OffsetDateTime getCreatedAt() {
		return this.createdAt;
	}

}
