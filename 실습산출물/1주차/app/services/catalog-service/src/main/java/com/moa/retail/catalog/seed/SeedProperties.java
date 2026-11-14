package com.moa.retail.catalog.seed;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * 시드 적재 설정.
 *
 * @param onStart SEED_ON_START — true 면 애플리케이션 시작 시(Readiness 전) 멱등 적재
 * @param dir SEED_DIR — 시드 JSON 폴더(파일 시스템). 비우면 jar 내장 classpath:seed/
 */
@ConfigurationProperties("catalog.seed")
public record SeedProperties(boolean onStart, String dir) {

	public String location() {
		if (this.dir == null || this.dir.isBlank()) {
			return "classpath:seed/";
		}
		String d = this.dir.trim().replace('\\', '/');
		if (d.startsWith("classpath:") || d.startsWith("file:")) {
			return d.endsWith("/") ? d : d + "/";
		}
		return "file:" + (d.endsWith("/") ? d : d + "/");
	}

}
