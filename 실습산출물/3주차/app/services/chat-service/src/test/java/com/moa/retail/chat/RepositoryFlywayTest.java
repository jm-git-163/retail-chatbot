package com.moa.retail.chat;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.moa.retail.chat.domain.ConversationEntity;
import com.moa.retail.chat.domain.ConversationRepository;
import com.moa.retail.chat.domain.MessageEntity;
import com.moa.retail.chat.domain.MessageRepository;
import com.moa.retail.chat.support.IntegrationTestBase;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.env.Environment;
import org.springframework.dao.DataAccessException;
import org.springframework.transaction.support.TransactionTemplate;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** Flyway V1(정본 DDL) 적용 + JPA validate + 저장·조회. */
class RepositoryFlywayTest extends IntegrationTestBase {

	@Autowired
	ConversationRepository conversations;

	@Autowired
	MessageRepository messages;

	@Autowired
	Environment environment;

	@Autowired
	TransactionTemplate tx;

	@Test
	void Flyway_V1이_chat_스키마에_적용되고_JPA는_validate_모드로_떴다() {
		Integer applied = this.jdbc
			.sql("SELECT COUNT(*) FROM chat.flyway_schema_history WHERE version = '1' AND success")
			.query(Integer.class)
			.single();
		assertThat(applied).isEqualTo(1);
		List<String> tables = this.jdbc
			.sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'chat' ORDER BY table_name")
			.query(String.class)
			.list();
		assertThat(tables).contains("conversation", "message", "feedback", "feedback_stats");
		// 컨텍스트가 떴다 = 엔티티 매핑이 V1 스키마와 맞는다(ddl-auto=validate)
		assertThat(this.environment.getProperty("spring.jpa.hibernate.ddl-auto")).isEqualTo("validate");
	}

	@Test
	void 대화와_메시지를_저장하고_seq_순서로_다시_읽는다() {
		UUID conversationId = this.tx.execute((s) -> {
			ConversationEntity c = this.conversations.save(new ConversationEntity("customer", OffsetDateTime.now()));
			this.messages.save(MessageEntity.user(c.getId(), "질문", false, "rq-1", OffsetDateTime.now()));
			this.messages.save(MessageEntity.assistant(c.getId(), "답변", "S1",
					"[{\"id\":\"P-1\",\"kind\":\"product\",\"title\":\"셔츠\"}]", null, true, false,
					"{\"model\":\"chat-large\"}", "rq-1", OffsetDateTime.now()));
			return c.getId();
		});
		List<MessageEntity> rows = this.messages.findByConversationIdOrderBySeqAsc(conversationId);
		assertThat(rows).extracting(MessageEntity::getRole).containsExactly("user", "assistant");
		assertThat(rows.get(0).getSeq()).isLessThan(rows.get(1).getSeq());
		assertThat(rows.get(1).getIntent()).isEqualTo("S1");
		assertThat(rows.get(1).isNeedsCheck()).isTrue();
		assertThat(rows.get(1).getCitations()).contains("\"P-1\"");
		String jsonType = this.jdbc.sql("SELECT jsonb_typeof(citations) FROM chat.message WHERE id = ?")
			.param(rows.get(1).getId())
			.query(String.class)
			.single();
		assertThat(jsonType).isEqualTo("array");
		assertThat(this.conversations.findById(conversationId)).get()
			.extracting(ConversationEntity::getUserType)
			.isEqualTo("customer");
	}

	@Test
	void DDL_제약이_살아있다_assistant는_intent_필수() {
		ConversationEntity c = this.conversations.save(new ConversationEntity("marketer", OffsetDateTime.now()));
		assertThatThrownBy(() -> this.messages.saveAndFlush(MessageEntity.assistant(c.getId(), "답변", null, "[]", null,
				false, false, null, "rq", OffsetDateTime.now())))
			.isInstanceOf(DataAccessException.class);
	}

}
