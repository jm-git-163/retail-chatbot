package com.moa.retail.chat.service;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import com.moa.retail.chat.domain.MessageEntity;
import com.moa.retail.chat.domain.MessageRepository;
import com.moa.retail.chat.web.ApiException;
import com.moa.retail.chat.web.dto.Feedback;
import com.moa.retail.chat.web.dto.FeedbackItem;
import com.moa.retail.chat.web.dto.FeedbackPage;
import com.moa.retail.chat.web.dto.FeedbackStat;
import com.moa.retail.chat.web.dto.Intent;
import com.moa.retail.chat.web.dto.Rating;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 피드백 기록·조회·집계(FR-16, 데이터 설계서 F6). */
@Service
public class FeedbackService {

	static final int EXCERPT_LENGTH = 80;

	private final JdbcClient jdbc;

	private final MessageRepository messages;

	public FeedbackService(JdbcClient jdbc, MessageRepository messages) {
		this.jdbc = jdbc;
		this.messages = messages;
	}

	/**
	 * 응답당 1건, 다시 누르면 덮어쓴다(created_at = 첫 평가 시각 유지 — DB 트리거).
	 * @throws ApiException 404 없는 메시지, 400 user 메시지에 평가
	 */
	@Transactional
	public Feedback record(String messageId, Rating rating) {
		UUID id = ChatHistoryService.parseUuid(messageId);
		MessageEntity message = (id != null) ? this.messages.findById(id).orElse(null) : null;
		if (message == null) {
			throw ApiException.notFound("메시지가 없습니다");
		}
		if (!"assistant".equals(message.getRole())) {
			throw ApiException.badRequest("피드백은 assistant 메시지에만 남길 수 있습니다");
		}
		return this.jdbc.sql("""
				INSERT INTO chat.feedback (message_id, rating) VALUES (:messageId, :rating)
				ON CONFLICT (message_id) DO UPDATE SET rating = EXCLUDED.rating
				RETURNING id, message_id, rating, created_at
				""")
			.param("messageId", id)
			.param("rating", rating.name())
			.query((rs, n) -> new Feedback(rs.getString("id"), rs.getString("message_id"),
					Rating.valueOf(rs.getString("rating")), rs.getObject("created_at", OffsetDateTime.class)))
			.single();
	}

	/** 마지막 평가 순(ix_feedback_updated). */
	@Transactional(readOnly = true)
	public FeedbackPage list(Rating rating, Intent intent, int page, int size) {
		StringBuilder where = new StringBuilder(" WHERE 1 = 1");
		Map<String, Object> params = new LinkedHashMap<>();
		if (rating != null) {
			where.append(" AND f.rating = :rating");
			params.put("rating", rating.name());
		}
		if (intent != null) {
			where.append(" AND m.intent = :intent");
			params.put("intent", intent.name());
		}
		String from = " FROM chat.feedback f JOIN chat.message m ON m.id = f.message_id";
		long total = this.jdbc.sql("SELECT COUNT(*)" + from + where).params(params).query(Long.class).single();
		Map<String, Object> pageParams = new LinkedHashMap<>(params);
		pageParams.put("limit", size);
		pageParams.put("offset", (long) page * size);
		List<FeedbackItem> items = new ArrayList<>(this.jdbc
			.sql("SELECT f.id, f.message_id, f.rating, f.created_at, m.conversation_id, m.intent, m.content" + from
					+ where + " ORDER BY f.updated_at DESC, f.id LIMIT :limit OFFSET :offset")
			.params(pageParams)
			.query((rs, n) -> new FeedbackItem(rs.getString("id"), rs.getString("message_id"),
					Rating.valueOf(rs.getString("rating")), rs.getObject("created_at", OffsetDateTime.class),
					rs.getString("conversation_id"), Intent.parse(rs.getString("intent")),
					excerpt(rs.getString("content"))))
			.list());
		return new FeedbackPage(items, page, size, total);
	}

	/** 시나리오별 👍 비율(AC-FR16-2) — 뷰 chat.feedback_stats. */
	@Transactional(readOnly = true)
	public List<FeedbackStat> stats() {
		return this.jdbc.sql("SELECT intent, up, down, up_ratio FROM chat.feedback_stats ORDER BY intent")
			.query((rs, n) -> new FeedbackStat(Intent.parse(rs.getString("intent")), rs.getLong("up"),
					rs.getLong("down"), rs.getDouble("up_ratio")))
			.list();
	}

	static String excerpt(String content) {
		if (content == null) {
			return null;
		}
		return (content.codePointCount(0, content.length()) <= EXCERPT_LENGTH) ? content
				: content.substring(0, content.offsetByCodePoints(0, EXCERPT_LENGTH)) + "…";
	}

}
