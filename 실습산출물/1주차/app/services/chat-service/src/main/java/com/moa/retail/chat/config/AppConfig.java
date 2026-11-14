package com.moa.retail.chat.config;

import io.netty.channel.ChannelOption;
import reactor.netty.http.client.HttpClient;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.reactive.ReactorClientHttpConnector;
import org.springframework.web.reactive.function.client.WebClient;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(ChatProperties.class)
public class AppConfig {

	/**
	 * agent-orchestrator SSE 클라이언트. 응답 타임아웃은 걸지 않는다 — 스트림 전체는 종단 마감(chat.stream.deadline)이 제한한다.
	 */
	@Bean
	public WebClient agentWebClient(ChatProperties properties) {
		HttpClient httpClient = HttpClient.create()
			.option(ChannelOption.CONNECT_TIMEOUT_MILLIS, (int) properties.stream().connectTimeout().toMillis());
		return WebClient.builder()
			.baseUrl(properties.agentOrchestratorUrl())
			.clientConnector(new ReactorClientHttpConnector(httpClient))
			.build();
	}

}
