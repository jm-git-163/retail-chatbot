package com.moa.retail.chat.domain;

import java.time.OffsetDateTime;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface ConversationRepository extends JpaRepository<ConversationEntity, UUID> {

	/** GET /api/chat/conversations — 최근순(ix_conversation_updated). */
	Page<ConversationEntity> findAllByOrderByUpdatedAtDescIdDesc(Pageable pageable);

	/**
	 * updated_at 만 갱신한다. 엔티티 전체 UPDATE 는 비동기 제목 저장과 겹치면 title 을 옛 값(NULL)으로 덮을 수 있어 쓰지 않는다.
	 */
	@Modifying(flushAutomatically = true, clearAutomatically = true)
	@Query("UPDATE ConversationEntity c SET c.updatedAt = :now WHERE c.id = :id")
	int touch(@Param("id") UUID id, @Param("now") OffsetDateTime now);

	/** 제목이 아직 없을 때만 넣는다(원자적). */
	@Modifying(flushAutomatically = true, clearAutomatically = true)
	@Query("UPDATE ConversationEntity c SET c.title = :title WHERE c.id = :id AND c.title IS NULL")
	int setTitleIfAbsent(@Param("id") UUID id, @Param("title") String title);

}
