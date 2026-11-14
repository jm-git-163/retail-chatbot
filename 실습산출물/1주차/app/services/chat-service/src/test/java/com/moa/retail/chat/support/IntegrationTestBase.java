package com.moa.retail.chat.support;

import org.junit.jupiter.api.BeforeEach;

import com.moa.retail.chat.TestcontainersConfiguration;

import org.springframework.ai.chat.model.ChatModel;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/**
 * 통합 테스트 공통: 실제 서버(무작위 포트) + Testcontainers PostgreSQL 17.2 + 가짜 orchestrator + ChatModel 목.
 * 종단 마감은 2초, 하트비트는 0.7초로 줄여 시간 관련 동작을 빠르게 확인한다.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
		properties = { "chat.stream.deadline=2s", "chat.stream.heartbeat=700ms", "chat.title.timeout=1s",
				"spring.ai.openai.api-key=test-placeholder-not-a-secret" })
@Import(TestcontainersConfiguration.class)
public abstract class IntegrationTestBase {

	protected static final FakeOrchestrator ORCHESTRATOR = FakeOrchestrator.start();

	@DynamicPropertySource
	static void orchestratorUrl(DynamicPropertyRegistry registry) {
		registry.add("chat.agent-orchestrator-url", ORCHESTRATOR::baseUrl);
	}

	@MockitoBean
	protected ChatModel chatModel;

	@LocalServerPort
	protected int port;

	@Autowired
	protected JdbcClient jdbc;

	@BeforeEach
	void cleanDatabase() {
		this.jdbc.sql("TRUNCATE chat.conversation CASCADE").update();
		ORCHESTRATOR.reset();
	}

}
