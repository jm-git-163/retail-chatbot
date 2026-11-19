package com.moa.retail.catalog.seed;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

/**
 * SEED_ON_START=true 일 때 시작 시 적재한다. ApplicationRunner 는 ReadinessState.ACCEPTING_TRAFFIC 이전에 실행되므로
 * 적재가 끝나기 전에는 readiness 가 UP 이 되지 않고, 적재가 실패하면 기동이 실패한다(fail-fast).
 */
@Component
@ConditionalOnProperty(name = "catalog.seed.on-start", havingValue = "true")
public class SeedRunner implements ApplicationRunner {

	private final SeedLoader loader;

	public SeedRunner(SeedLoader loader) {
		this.loader = loader;
	}

	@Override
	public void run(ApplicationArguments args) {
		this.loader.load();
	}

}
