package com.moa.retail.catalog.config;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.ZoneId;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * "지금" 을 주입한다(데이터설계서 D-7·§5.3). catalog.clock.fixed(CATALOG_CLOCK_FIXED)에 오프셋 포함 시각을 주면 고정 시계,
 * 비우면 시스템 시계. 프로모션 진행 중 판정의 기본 activeAt 과 상세의 active 계산에 쓴다.
 */
@Configuration(proxyBeanMethods = false)
public class ClockConfig {

	public static final ZoneId KST = ZoneId.of("Asia/Seoul");

	@Bean
	Clock clock(@Value("${catalog.clock.fixed:}") String fixed) {
		if (fixed == null || fixed.isBlank()) {
			return Clock.system(KST);
		}
		return Clock.fixed(OffsetDateTime.parse(fixed.trim()).toInstant(), KST);
	}

}
