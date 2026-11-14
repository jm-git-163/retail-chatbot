package com.moa.retail.chat.domain;

import java.util.List;
import java.util.UUID;

import org.springframework.data.domain.Limit;
import org.springframework.data.jpa.repository.JpaRepository;

public interface MessageRepository extends JpaRepository<MessageEntity, UUID> {

	/** 저장 순서(seq) 오름차순 — AC-FR15-2. created_at 은 같은 값이 나올 수 있어 쓰지 않는다. */
	List<MessageEntity> findByConversationIdOrderBySeqAsc(UUID conversationId);

	/** 최근 N턴(FR-20, 최대 6) — 역순으로 읽은 뒤 뒤집는다. */
	List<MessageEntity> findByConversationIdOrderBySeqDesc(UUID conversationId, Limit limit);

}
