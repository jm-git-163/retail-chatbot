package com.moa.retail.chat.service;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

import tools.jackson.core.JacksonException;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.config.ChatProperties;
import com.moa.retail.chat.domain.ConversationEntity;
import com.moa.retail.chat.domain.ConversationRepository;
import com.moa.retail.chat.domain.FeedbackEntity;
import com.moa.retail.chat.domain.FeedbackRepository;
import com.moa.retail.chat.domain.MessageEntity;
import com.moa.retail.chat.domain.MessageRepository;
import com.moa.retail.chat.pii.PiiMasker;
import com.moa.retail.chat.stream.AgentRequest.HistoryTurn;
import com.moa.retail.chat.web.ApiException;
import com.moa.retail.chat.web.dto.ChatRequest;
import com.moa.retail.chat.web.dto.Citation;
import com.moa.retail.chat.web.dto.Conversation;
import com.moa.retail.chat.web.dto.ConversationPage;
import com.moa.retail.chat.web.dto.Intent;
import com.moa.retail.chat.web.dto.Message;
import com.moa.retail.chat.web.dto.Rating;
import com.moa.retail.chat.web.dto.Role;
import com.moa.retail.chat.web.dto.UserType;

import org.springframework.data.domain.Limit;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 대화·메시지 저장과 조회(FR-15, FR-20). */
@Service
public class ChatHistoryService {

	private static final TypeReference<List<Citation>> CITATIONS = new TypeReference<>() {
	};

	private final ConversationRepository conversations;

	private final MessageRepository messages;

	private final FeedbackRepository feedbacks;

	private final PiiMasker masker;

	private final JsonMapper jsonMapper;

	private final ChatProperties properties;

	public ChatHistoryService(ConversationRepository conversations, MessageRepository messages,
			FeedbackRepository feedbacks, PiiMasker masker, JsonMapper jsonMapper, ChatProperties properties) {
		this.conversations = conversations;
		this.messages = messages;
		this.feedbacks = feedbacks;
		this.masker = masker;
		this.jsonMapper = jsonMapper;
		this.properties = properties;
	}

	/**
	 * 한 턴의 시작: 대화 생성/조회 → 최근 턴 읽기 → 개인정보 마스킹 → user 메시지 저장.
	 * @throws ApiException 400 — conversation_id 형식 오류·없는 대화
	 */
	@Transactional
	public Turn startTurn(ChatRequest request, String requestId) {
		OffsetDateTime now = OffsetDateTime.now();
		ConversationEntity conversation;
		boolean created;
		if (request.conversationId() == null || request.conversationId().isBlank()) {
			conversation = this.conversations.save(new ConversationEntity(request.userType().name(), now));
			created = true;
		}
		else {
			UUID id = parseUuid(request.conversationId());
			if (id == null) {
				throw ApiException.badRequest("conversation_id 형식이 올바르지 않습니다");
			}
			conversation = this.conversations.findById(id)
				.orElseThrow(() -> ApiException.badRequest("conversation_id 에 해당하는 대화가 없습니다"));
			created = false;
		}
		List<HistoryTurn> history = created ? List.of() : recentHistory(conversation.getId());
		PiiMasker.Result masked = this.masker.mask(request.message());
		MessageEntity user = this.messages
			.save(MessageEntity.user(conversation.getId(), masked.text(), masked.masked(), requestId, now));
		if (!created) {
			this.conversations.touch(conversation.getId(), now);
		}
		return new Turn(conversation.getId(), created, user.getId(), masked.text(), masked.masked(), history);
	}

	/** done 수신 시 assistant 메시지 저장. 답변도 한 번 더 마스킹한다(로그·이력 원문 0건, NFR-04). */
	@Transactional
	public UUID saveAssistant(UUID conversationId, String content, String intent, String citationsJson,
			String variantsJson, boolean needsCheck, String usageJson, String requestId) {
		OffsetDateTime now = OffsetDateTime.now();
		PiiMasker.Result masked = this.masker.mask(content);
		MessageEntity saved = this.messages.save(MessageEntity.assistant(conversationId, masked.text(), intent,
				citationsJson, variantsJson, needsCheck, masked.masked(), usageJson, requestId, now));
		this.conversations.touch(conversationId, now);
		return saved.getId();
	}

	/** 제목이 아직 없을 때만 넣는다. */
	@Transactional
	public boolean setTitleIfAbsent(UUID conversationId, String title) {
		return this.conversations.setTitleIfAbsent(conversationId, title) == 1;
	}

	@Transactional(readOnly = true)
	public ConversationPage listConversations(int page, int size) {
		Page<ConversationEntity> result = this.conversations
			.findAllByOrderByUpdatedAtDescIdDesc(PageRequest.of(page, size));
		List<Conversation> items = result.getContent()
			.stream()
			.map((c) -> new Conversation(c.getId().toString(), c.getTitle(), UserType.valueOf(c.getUserType()),
					c.getCreatedAt(), c.getUpdatedAt()))
			.toList();
		return new ConversationPage(items, page, size, result.getTotalElements());
	}

	/** @throws ApiException 404 — 없는 대화(형식 오류 포함) */
	@Transactional(readOnly = true)
	public List<Message> listMessages(String conversationId) {
		UUID id = parseUuid(conversationId);
		if (id == null || !this.conversations.existsById(id)) {
			throw ApiException.notFound("대화가 없습니다");
		}
		List<MessageEntity> rows = this.messages.findByConversationIdOrderBySeqAsc(id);
		Map<UUID, String> ratings = this.feedbacks
			.findByMessageIdIn(rows.stream().map(MessageEntity::getId).toList())
			.stream()
			.collect(Collectors.toMap(FeedbackEntity::getMessageId, FeedbackEntity::getRating));
		return rows.stream()
			.map((m) -> new Message(m.getId().toString(), Role.valueOf(m.getRole()), m.getContent(),
					Intent.parse(m.getIntent()), readCitations(m.getCitations()),
					ratings.containsKey(m.getId()) ? Rating.valueOf(ratings.get(m.getId())) : null, m.getCreatedAt()))
			.toList();
	}

	/**
	 * 최근 N턴(FR-20). 답변이 저장되지 않은(짝 없는) user 메시지는 뺀다 — router 이전 오류로 끝난 턴이나
	 * 같은 질문 재시도 때문에 user 턴이 연속으로 들어가지 않게 한다.
	 */
	private List<HistoryTurn> recentHistory(UUID conversationId) {
		int turns = this.properties.stream().historyTurns();
		List<MessageEntity> recent = new ArrayList<>(
				this.messages.findByConversationIdOrderBySeqDesc(conversationId, Limit.of(turns * 4)));
		Collections.reverse(recent);
		List<MessageEntity> paired = new ArrayList<>();
		for (int i = 0; i < recent.size(); i++) {
			MessageEntity m = recent.get(i);
			boolean answered = i + 1 < recent.size() && "assistant".equals(recent.get(i + 1).getRole());
			if (!"user".equals(m.getRole()) || answered) {
				paired.add(m);
			}
		}
		List<MessageEntity> last = paired.subList(Math.max(0, paired.size() - turns), paired.size());
		return last.stream().map(this::toHistoryTurn).toList();
	}

	private HistoryTurn toHistoryTurn(MessageEntity m) {
		if (!"assistant".equals(m.getRole())) {
			return new HistoryTurn(m.getRole(), m.getContent(), null, null);
		}
		List<String> productIds = new ArrayList<>();
		List<String> promotionIds = new ArrayList<>();
		for (JsonNode c : readTree(m.getCitations())) {
			String kind = c.path("kind").asString("");
			String citationId = c.path("id").asString("");
			if (citationId.isEmpty()) {
				continue;
			}
			if ("product".equals(kind)) {
				productIds.add(citationId);
			}
			else if ("promotion".equals(kind)) {
				promotionIds.add(citationId);
			}
		}
		return new HistoryTurn(m.getRole(), m.getContent(), productIds, promotionIds);
	}

	private List<Citation> readCitations(String json) {
		try {
			return (json == null) ? List.of() : this.jsonMapper.readValue(json, CITATIONS);
		}
		catch (JacksonException ex) {
			return List.of();
		}
	}

	private JsonNode readTree(String json) {
		try {
			return this.jsonMapper.readTree((json != null) ? json : "[]");
		}
		catch (JacksonException ex) {
			return this.jsonMapper.createArrayNode();
		}
	}

	static UUID parseUuid(String value) {
		try {
			return (value == null) ? null : UUID.fromString(value);
		}
		catch (IllegalArgumentException ex) {
			return null;
		}
	}

	/** 스트림 한 턴의 시작 상태. */
	public record Turn(UUID conversationId, boolean newConversation, UUID userMessageId, String maskedMessage,
			boolean piiMasked, List<HistoryTurn> history) {
	}

}
