package com.moa.retail.chat;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.moa.retail.chat.domain.ConversationEntity;
import com.moa.retail.chat.domain.ConversationRepository;
import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;
import com.moa.retail.chat.title.TitleService;

import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.beans.factory.annotation.Autowired;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.BDDMockito.given;
import static org.mockito.Mockito.timeout;
import static org.mockito.Mockito.verify;

/** 대화 제목 요약 — ChatModel 목으로 성공·실패·타임아웃(대체 제목). */
class TitleServiceTest extends IntegrationTestBase {

	@Autowired
	TitleService titleService;

	@Autowired
	ConversationRepository conversations;

	private static ChatResponse reply(String text) {
		return new ChatResponse(List.of(new Generation(new AssistantMessage(text))));
	}

	private UUID newConversation() {
		return this.conversations.save(new ConversationEntity("customer", OffsetDateTime.now())).getId();
	}

	private String titleOf(UUID id) {
		return this.conversations.findById(id).orElseThrow().getTitle();
	}

	@Test
	void 요약에_성공하면_모델_응답을_제목으로_저장한다() throws Exception {
		given(this.chatModel.call(any(Prompt.class))).willReturn(reply("\"여름 린넨 셔츠 추천\"\n"));
		UUID id = newConversation();

		String title = this.titleService.generateAsync(id, "여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘", "title-req-1")
			.get(5, TimeUnit.SECONDS);

		assertThat(title).isEqualTo("여름 린넨 셔츠 추천");
		assertThat(titleOf(id)).isEqualTo("여름 린넨 셔츠 추천");
		ArgumentCaptor<Prompt> prompt = ArgumentCaptor.forClass(Prompt.class);
		verify(this.chatModel).call(prompt.capture());
		assertThat(prompt.getValue().getOptions().getModel()).isEqualTo("chat-small");
		assertThat(prompt.getValue().getUserMessage().getText()).isEqualTo("여름 출근용 린넨 셔츠 5만 원 이하로 추천해 줘");
	}

	@Test
	void 모델이_실패하면_질문_앞부분으로_대체한다() throws Exception {
		given(this.chatModel.call(any(Prompt.class))).willThrow(new IllegalStateException("gateway down"));
		UUID id = newConversation();
		String question = "온라인에서 산 린넨 셔츠를 집 근처 매장에서 반품할 수 있는지 알려 주세요";

		String title = this.titleService.generateAsync(id, question, "title-req-2").get(5, TimeUnit.SECONDS);

		assertThat(title).isEqualTo(question.substring(0, 30) + "…");
		assertThat(titleOf(id)).isEqualTo(title);
	}

	@Test
	void 모델이_마감을_넘기면_대체_제목() throws Exception {
		given(this.chatModel.call(any(Prompt.class))).willAnswer((inv) -> {
			Thread.sleep(3000);
			return reply("늦은 제목");
		});
		UUID id = newConversation();
		long started = System.nanoTime();

		String title = this.titleService.generateAsync(id, "짧은 질문", "title-req-3").get(5, TimeUnit.SECONDS);

		assertThat(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started)).isLessThan(2500L);
		assertThat(title).isEqualTo("짧은 질문");
		assertThat(titleOf(id)).isEqualTo("짧은 질문");
	}

	@Test
	void 빈_응답이면_대체_제목() throws Exception {
		given(this.chatModel.call(any(Prompt.class))).willReturn(reply("   "));
		UUID id = newConversation();
		assertThat(this.titleService.generateAsync(id, "질문", "title-req-4").get(5, TimeUnit.SECONDS)).isEqualTo("질문");
	}

	@Test
	void 첫_질문_스트림이_제목_생성을_비동기로_시작하고_스트림은_막지_않는다() throws Exception {
		// 제목 요약은 스트림과 별개 스레드에서 돈다. 스트림이 끝난 뒤 제목이 저장되는지 본다.
		given(this.chatModel.call(any(Prompt.class))).willAnswer((inv) -> {
			Thread.sleep(300);
			return reply("린넨 셔츠 추천");
		});
		SseClient.Result result = SseClient.stream(SseClient
			.post(this.port, "/api/chat/stream",
					"{\"conversation_id\":null,\"message\":\"린넨 셔츠 추천해 줘\",\"user_type\":\"customer\"}", "title-req-5")
			.build(), Integer.MAX_VALUE);
		assertThat(result.last().event()).isEqualTo("done");
		String conversationId = tools.jackson.databind.json.JsonMapper.builder()
			.build()
			.readTree(result.last().data())
			.get("conversation_id")
			.asString();
		verify(this.chatModel, timeout(3000)).call(any(Prompt.class));
		await().atMost(Duration.ofSeconds(5)).until(() -> titleOf(UUID.fromString(conversationId)) != null);
		assertThat(titleOf(UUID.fromString(conversationId))).isEqualTo("린넨 셔츠 추천");
	}

}
