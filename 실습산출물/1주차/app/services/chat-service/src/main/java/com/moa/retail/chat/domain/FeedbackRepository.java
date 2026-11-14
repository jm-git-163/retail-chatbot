package com.moa.retail.chat.domain;

import java.util.Collection;
import java.util.List;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

public interface FeedbackRepository extends JpaRepository<FeedbackEntity, UUID> {

	List<FeedbackEntity> findByMessageIdIn(Collection<UUID> messageIds);

}
