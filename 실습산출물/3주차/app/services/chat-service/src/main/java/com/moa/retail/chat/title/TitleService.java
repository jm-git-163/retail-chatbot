package com.moa.retail.chat.title;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;

import com.moa.retail.chat.config.ChatProperties;
import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.service.ChatHistoryService;

import org.springframework.ai.chat.messages.SystemMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.openai.OpenAiChatOptions;
import org.springframework.stereotype.Service;

/**
 * 대화 제목 요약 — Spring AI ChatModel(OpenAI 호환) → ai-gateway 별칭 chat-small.
 * 입력은 마스킹된 첫 질문만 쓴다(D-6). 스트림과 별개로 비동기 실행하고, 실패·타임아웃이면 질문 앞부분으로 대체한다.
 */
@Service
public class TitleService {

	private static final Logger log = LoggerFactory.getLogger(TitleService.class);

	static final int MAX_TITLE_LENGTH = 100;

	private static final String SYSTEM_PROMPT = """
			너는 대화 제목을 짓는다. 사용자의 첫 질문을 20자 이내의 한국어 명사구 제목 하나로 요약해라.
			따옴표·마침표·설명 없이 제목만 출력한다.""";

	private final ChatModel chatModel;

	private final ChatHistoryService history;

	private final ChatProperties properties;

	private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();

	public TitleService(ChatModel chatModel, ChatHistoryService history, ChatProperties properties) {
		this.chatModel = chatModel;
		this.history = history;
		this.properties = properties;
	}

	/**
	 * 비동기로 제목을 만들어 저장한다. 호출 스레드를 막지 않는다.
	 * @return 저장한 제목(테스트·관측용). 저장 자체가 실패하면 예외로 완료된다.
	 */
	public CompletableFuture<String> generateAsync(UUID conversationId, String maskedQuestion, String requestId) {
		long timeoutMs = this.properties.title().timeout().toMillis();
		return CompletableFuture.supplyAsync(() -> summarize(maskedQuestion, requestId), this.executor)
			.orTimeout(timeoutMs, TimeUnit.MILLISECONDS)
			.handleAsync((title, ex) -> {
				String finalTitle = title;
				if (ex != null || title == null) {
					withMdc(requestId, () -> log.warn("제목 요약 실패 — 질문 앞부분으로 대체 cause={}",
							(ex != null) ? rootName(ex) : "빈 응답"));
					finalTitle = fallback(maskedQuestion);
				}
				try {
					boolean saved = this.history.setTitleIfAbsent(conversationId, finalTitle);
					withMdc(requestId, () -> log.info("대화 제목 저장 saved={} fallback={}", saved, ex != null || title == null));
				}
				catch (RuntimeException saveError) {
					withMdc(requestId, () -> log.warn("대화 제목 저장 실패 cause={}", saveError.getClass().getName()));
					throw saveError;
				}
				return finalTitle;
			}, this.executor);
	}

	String summarize(String maskedQuestion, String requestId) {
		OpenAiChatOptions options = OpenAiChatOptions.builder()
			.model(this.properties.title().model())
			.customHeaders(Map.of(RequestIdFilter.HEADER, requestId))
			// 설계서 §3.3: 본문 metadata.request_id. OpenAiChatOptions.metadata 는 Spring AI 2.0.1 설정 메타데이터
			// (spring.ai.openai.chat.metadata: Map<String,String>)에 있는 옵션이고, 요청 본문 metadata 로 나가는 것은
			// TitleSpringAiGatewayTest 가 가짜 게이트웨이에서 확인한다.
			.metadata(Map.of("request_id", requestId))
			.build();
		Prompt prompt = new Prompt(List.of(new SystemMessage(SYSTEM_PROMPT), new UserMessage(maskedQuestion)),
				options);
		ChatResponse response = this.chatModel.call(prompt);
		String text = (response != null && response.getResult() != null && response.getResult().getOutput() != null)
				? response.getResult().getOutput().getText() : null;
		return clean(text);
	}

	static String clean(String text) {
		if (text == null) {
			return null;
		}
		String t = text.strip().lines().findFirst().orElse("").strip();
		t = t.replaceAll("^[\"'“”‘’「」\\s]+|[\"'“”‘’「」.\\s]+$", "");
		if (t.isEmpty()) {
			return null;
		}
		return truncate(t, MAX_TITLE_LENGTH);
	}

	String fallback(String maskedQuestion) {
		String q = (maskedQuestion == null) ? "" : maskedQuestion.strip().replaceAll("\\s+", " ");
		if (q.isEmpty()) {
			return "새 대화";
		}
		int n = this.properties.title().fallbackLength();
		return (q.codePointCount(0, q.length()) <= n) ? q : truncate(q, n) + "…";
	}

	private static String truncate(String s, int maxCodePoints) {
		if (s.codePointCount(0, s.length()) <= maxCodePoints) {
			return s;
		}
		return s.substring(0, s.offsetByCodePoints(0, maxCodePoints));
	}

	private static String rootName(Throwable ex) {
		Throwable t = ex;
		while (t.getCause() != null && t.getCause() != t) {
			t = t.getCause();
		}
		return t.getClass().getSimpleName();
	}

	private static void withMdc(String requestId, Runnable action) {
		MDC.put(RequestIdFilter.MDC_KEY, requestId);
		try {
			action.run();
		}
		finally {
			MDC.remove(RequestIdFilter.MDC_KEY);
		}
	}

	@PreDestroy
	void shutdown() {
		this.executor.shutdownNow();
	}

}
