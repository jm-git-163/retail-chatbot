package com.moa.retail.chat.config;

import java.time.Duration;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * chat-service 설정. 값은 application.properties → 환경 변수에서 온다.
 *
 * @param agentOrchestratorUrl agent-orchestrator 기본 주소(`/agent/stream` 을 붙인다)
 */
@ConfigurationProperties(prefix = "chat")
public record ChatProperties(String agentOrchestratorUrl, Stream stream, Title title) {

	/**
	 * @param deadline 종단 마감(아키텍처 §4.2 ①, 기본 90초) — 넘으면 error UPSTREAM_TIMEOUT
	 * @param heartbeat `: ping` 주석 줄 간격(§3.2, 15초)
	 * @param connectTimeout orchestrator 연결 타임아웃
	 * @param historyTurns orchestrator 에 넘기는 최근 턴 수(agent.yaml maxItems 6, FR-20)
	 */
	public record Stream(Duration deadline, Duration heartbeat, Duration connectTimeout, int historyTurns) {
	}

	/**
	 * @param model ai-gateway 모델 별칭(chat-small)
	 * @param timeout 제목 요약 1회 상한 — 넘으면 질문 앞부분으로 대체
	 * @param fallbackLength 대체 제목 길이(글자)
	 */
	public record Title(String model, Duration timeout, int fallbackLength) {
	}

}
