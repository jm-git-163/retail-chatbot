package com.moa.retail.chat.stream;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;

import org.reactivestreams.Publisher;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import com.moa.retail.chat.config.ChatProperties;
import com.moa.retail.chat.config.RequestIdFilter;
import com.moa.retail.chat.service.ChatHistoryService;
import com.moa.retail.chat.web.dto.Intent;

import org.springframework.http.codec.ServerSentEvent;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClientResponseException;

/**
 * orchestrator SSE → 클라이언트 SSE 순차 중계(설계서 §2 통신 방식, §6).
 * <ul>
 * <li>이벤트는 받는 즉시 하나씩 내보낸다(concatMap — 모으지 않는다).</li>
 * <li>token 누적·reset 반영·citation 수집 → done 에서 assistant 메시지 저장 후 conversation_id·message_id 보강.</li>
 * <li>종단 마감 초과 → error UPSTREAM_TIMEOUT, 하위 연결 실패 → error INTERNAL, 중간 끊김 → error LLM_STREAM_INTERRUPTED.</li>
 * <li>done/error 하나로 끝나면 하위 구독을 취소한다. 클라이언트가 끊어도 취소가 하위로 전파된다.</li>
 * </ul>
 */
@Service
public class ChatStreamService {

	private static final Logger log = LoggerFactory.getLogger(ChatStreamService.class);

	private final AgentClient agentClient;

	private final ChatHistoryService history;

	private final JsonMapper jsonMapper;

	private final ChatProperties properties;

	public ChatStreamService(AgentClient agentClient, ChatHistoryService history, JsonMapper jsonMapper,
			ChatProperties properties) {
		this.agentClient = agentClient;
		this.history = history;
		this.jsonMapper = jsonMapper;
		this.properties = properties;
	}

	public Flux<ServerSentEvent<String>> relay(UUID conversationId, AgentRequest request, String requestId) {
		return Flux.defer(() -> {
			RelayState state = new RelayState(conversationId, requestId);
			Flux<Signal> upstream = this.agentClient.stream(request, requestId)
				.<Signal>map(Signal.Upstream::new)
				.concatWith(Mono.just(new Signal.Eof()))
				.onErrorResume((ex) -> Mono.just(new Signal.Failure(ex)));
			Flux<Signal> deadline = Mono.delay(this.properties.stream().deadline())
				.<Signal>map((t) -> new Signal.Timeout())
				.flux();
			Flux<Signal> heartbeat = Flux
				.interval(this.properties.stream().heartbeat(), this.properties.stream().heartbeat())
				.map((t) -> new Signal.Ping());
			return Flux.merge(upstream, deadline, heartbeat)
				.concatMap((signal) -> handle(signal, state))
				.takeUntil(ChatStreamService::isTerminal)
				.doOnCancel(() -> withMdc(requestId, () -> log.info("클라이언트 연결 종료 — 하위 스트림 취소")));
		});
	}

	static boolean isTerminal(ServerSentEvent<String> event) {
		return "done".equals(event.event()) || "error".equals(event.event());
	}

	private Publisher<ServerSentEvent<String>> handle(Signal signal, RelayState state) {
		if (state.finished) {
			return Flux.empty();
		}
		return switch (signal) {
			case Signal.Ping ping -> Flux.just(ServerSentEvent.<String>builder().comment("ping").build());
			case Signal.Timeout timeout -> Flux.just(error(state, "UPSTREAM_TIMEOUT",
					"응답 시간(" + this.properties.stream().deadline().toSeconds() + "초)을 넘었습니다. 다시 시도해 주세요.",
					true));
			case Signal.Eof eof -> Flux.just(error(state, "LLM_STREAM_INTERRUPTED",
					"답변 스트림이 중간에 끊겼습니다. 다시 시도해 주세요.", true));
			case Signal.Failure failure -> Flux.just(failure(state, failure.error()));
			case Signal.Upstream upstream -> onUpstream(state, upstream.event());
		};
	}

	private Publisher<ServerSentEvent<String>> onUpstream(RelayState state, ServerSentEvent<String> event) {
		state.received = true;
		if (event.event() == null && event.data() == null) {
			// 하위의 주석 줄(하트비트 등)은 중계하지 않는다 — 하트비트는 chat-service 가 따로 보낸다.
			return Flux.empty();
		}
		String name =(event.event() != null) ? event.event() : "message";
		String data = (event.data() != null) ? event.data() : "";
		switch (name) {
			case "done" -> {
				return onDone(state, data);
			}
			case "error" -> {
				state.finished = true;
				JsonNode node = parse(data);
				withMdc(state.requestId, () -> log.warn("orchestrator error 이벤트 중계 code={} retryable={}",
						node.path("code").asString("?"), node.path("retryable").asString("?")));
			}
			case "token" -> {
				JsonNode node = parse(data);
				state.tokens.add(new Token(intOrNull(node.get("variant")), node.path("text").asString("")));
			}
			case "reset" -> {
				Integer variant = intOrNull(parse(data).get("variant"));
				if (variant == null) {
					state.tokens.clear();
				}
				else {
					state.tokens.removeIf((t) -> variant.equals(t.variant()));
				}
			}
			case "citation" -> {
				JsonNode node = parse(data);
				if (node instanceof ObjectNode object) {
					ObjectNode citation = object.deepCopy();
					citation.remove("type");
					state.citations.add(citation);
				}
			}
			case "agent" -> {
				String intent = parse(data).path("intent").asString(null);
				if (Intent.parse(intent) != null) {
					state.lastIntent = intent;
				}
			}
			default -> {
				// 계약 밖 이벤트도 그대로 중계한다.
			}
		}
		return Flux.just(event(state, name, data));
	}

	private Publisher<ServerSentEvent<String>> onDone(RelayState state, String data) {
		state.finished = true;
		return Mono.fromCallable(() -> persistDone(state, data))
			.subscribeOn(Schedulers.boundedElastic())
			.onErrorResume((ex) -> {
				withMdc(state.requestId, () -> log.error("done 처리 실패: {}", ex.getClass().getName(), ex));
				return Mono.just(error(state, "INTERNAL", "답변을 저장하지 못했습니다. 다시 시도해 주세요.", true));
			});
	}

	private ServerSentEvent<String> persistDone(RelayState state, String data) {
		JsonNode parsed = parse(data);
		if (!(parsed instanceof ObjectNode done)) {
			throw new IllegalStateException("done data 가 JSON 객체가 아님");
		}
		String intent = done.path("intent").asString(null);
		if (Intent.parse(intent) == null) {
			intent = state.lastIntent;
		}
		if (intent == null) {
			throw new IllegalStateException("done 에 intent 가 없음");
		}
		JsonNode variants = done.get("variants");
		JsonNode usage = done.get("usage");
		UUID messageId = this.history.saveAssistant(state.conversationId, state.content(), intent,
				this.jsonMapper.writeValueAsString(state.citations),
				(variants != null && variants.isArray()) ? this.jsonMapper.writeValueAsString(variants) : null,
				done.path("needs_check").asBoolean(false),
				(usage != null && usage.isObject()) ? this.jsonMapper.writeValueAsString(usage) : null,
				state.requestId);
		done.put("conversation_id", state.conversationId.toString());
		done.put("message_id", messageId.toString());
		if (!done.hasNonNull("request_id")) {
			done.put("request_id", state.requestId);
		}
		withMdc(state.requestId, () -> log.info("assistant 메시지 저장 intent={} citations={} tokens={}",
				done.path("intent").asString(""), state.citations.size(), state.tokens.size()));
		return event(state, "done", this.jsonMapper.writeValueAsString(done));
	}

	private ServerSentEvent<String> failure(RelayState state, Throwable ex) {
		if (ex instanceof WebClientResponseException response) {
			int status = response.getStatusCode().value();
			withMdc(state.requestId, () -> log.warn("orchestrator HTTP {} 응답", status));
			if (status >= 400 && status < 500) {
				return error(state, "BAD_REQUEST", "요청을 처리할 수 없습니다(orchestrator HTTP " + status + ").", false);
			}
			return error(state, "INTERNAL", "답변 서비스 오류입니다(orchestrator HTTP " + status + "). 다시 시도해 주세요.", true);
		}
		withMdc(state.requestId, () -> log.warn("orchestrator 스트림 실패 received={} cause={}", state.received,
				ex.getClass().getName()));
		if (!state.received) {
			return error(state, "INTERNAL", "답변 서비스(agent-orchestrator)에 연결하지 못했습니다. 다시 시도해 주세요.", true);
		}
		return error(state, "LLM_STREAM_INTERRUPTED", "답변 스트림이 중간에 끊겼습니다. 다시 시도해 주세요.", true);
	}

	private ServerSentEvent<String> error(RelayState state, String code, String message, boolean retryable) {
		state.finished = true;
		ObjectNode node = this.jsonMapper.createObjectNode();
		node.put("type", "error");
		node.put("code", code);
		node.put("message", message);
		node.put("retryable", retryable);
		node.put("request_id", state.requestId);
		withMdc(state.requestId, () -> log.warn("error 이벤트 전송 code={}", code));
		return event(state, "error", this.jsonMapper.writeValueAsString(node));
	}

	private ServerSentEvent<String> event(RelayState state, String name, String data) {
		return ServerSentEvent.<String>builder().id(Long.toString(state.nextId++)).event(name).data(data).build();
	}

	private JsonNode parse(String data) {
		try {
			return this.jsonMapper.readTree(data);
		}
		catch (JacksonException ex) {
			return this.jsonMapper.missingNode();
		}
	}

	private static Integer intOrNull(JsonNode node) {
		return (node != null && node.isNumber()) ? node.asInt() : null;
	}

	private static void withMdc(String requestId, Runnable action) {
		String previous = MDC.get(RequestIdFilter.MDC_KEY);
		MDC.put(RequestIdFilter.MDC_KEY, requestId);
		try {
			action.run();
		}
		finally {
			if (previous != null) {
				MDC.put(RequestIdFilter.MDC_KEY, previous);
			}
			else {
				MDC.remove(RequestIdFilter.MDC_KEY);
			}
		}
	}

	sealed interface Signal {

		record Upstream(ServerSentEvent<String> event) implements Signal {
		}

		record Eof() implements Signal {
		}

		record Failure(Throwable error) implements Signal {
		}

		record Timeout() implements Signal {
		}

		record Ping() implements Signal {
		}

	}

	record Token(Integer variant, String text) {
	}

	/** 한 스트림의 상태. concatMap 이 신호를 하나씩 처리하므로 동시 접근이 없다. */
	private final class RelayState {

		final UUID conversationId;

		final String requestId;

		final List<Token> tokens = new ArrayList<>();

		final ArrayNode citations = ChatStreamService.this.jsonMapper.createArrayNode();

		long nextId;

		boolean received;

		boolean finished;

		String lastIntent;

		RelayState(UUID conversationId, String requestId) {
			this.conversationId = conversationId;
			this.requestId = requestId;
		}

		/** 화면에 남은 token 을 이어 붙인다. S4(variant)는 안 번호 순으로 빈 줄을 두고 잇는다. */
		String content() {
			boolean hasVariant = this.tokens.stream().anyMatch((t) -> t.variant() != null);
			if (!hasVariant) {
				StringBuilder sb = new StringBuilder();
				this.tokens.forEach((t) -> sb.append(t.text()));
				return sb.toString();
			}
			Map<Integer, StringBuilder> byVariant = new TreeMap<>();
			for (Token t : this.tokens) {
				byVariant.computeIfAbsent((t.variant() != null) ? t.variant() : 0, (k) -> new StringBuilder())
					.append(t.text());
			}
			StringBuilder sb = new StringBuilder();
			Iterator<StringBuilder> it = byVariant.values().iterator();
			while (it.hasNext()) {
				sb.append(it.next());
				if (it.hasNext()) {
					sb.append("\n\n");
				}
			}
			return sb.toString();
		}

	}

}
