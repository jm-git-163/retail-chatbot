package com.moa.retail.catalog;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import com.moa.retail.catalog.seed.SeedLoader;
import com.moa.retail.catalog.support.SeedFixture;
import org.junit.jupiter.api.Test;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.assertj.core.api.Assertions.assertThat;

/** Flyway V1 적용 · ddl-auto=validate 기동 · 시드 건수 = 시드 JSON 건수 · 재적재 멱등. */
class SeedLoadingTest extends IntegrationTestBase {

	@Autowired
	SeedLoader loader;

	@Autowired
	JdbcTemplate jdbc;

	@Test
	void flywayV1AppliedToCatalogSchemaAndHibernateValidated() {
		List<Map<String, Object>> history = this.jdbc
			.queryForList("SELECT version, success FROM catalog.flyway_schema_history WHERE version IS NOT NULL");
		assertThat(history).hasSize(1);
		assertThat(history.get(0)).containsEntry("version", "1").containsEntry("success", true);
		// 컨텍스트가 떴다 = 엔티티 매핑이 V1 스키마에 대해 validate 를 통과했다(불일치면 기동 실패)
		assertThat(this.environment.getProperty("spring.jpa.hibernate.ddl-auto")).isEqualTo("validate");
		assertThat(this.jdbc.queryForObject(
				"SELECT count(*) FROM information_schema.tables WHERE table_schema = 'catalog' AND table_type = 'BASE TABLE'",
				Integer.class))
			.isEqualTo(SeedLoader.TABLES.size() + 1); // + flyway_schema_history
	}

	@Test
	void countsAfterStartupSeedEqualSeedFiles() {
		Map<String, Long> expected = SeedFixture.expectedCounts();
		assertThat(expected.values()).allMatch((n) -> n > 0);
		assertThat(this.loader.counts()).isEqualTo(expected);
	}

	@Test
	void reloadIsIdempotent() {
		Map<String, Long> before = this.loader.counts();
		String priceBefore = this.jdbc.queryForObject("SELECT price::text FROM catalog.product WHERE id = 'P-1023'",
				String.class);
		Map<String, Long> afterFirst = this.loader.load();
		Map<String, Long> afterSecond = this.loader.load();
		assertThat(afterFirst).isEqualTo(before);
		assertThat(afterSecond).isEqualTo(before).isEqualTo(SeedFixture.expectedCounts());
		assertThat(this.jdbc.queryForObject("SELECT price::text FROM catalog.product WHERE id = 'P-1023'", String.class))
			.isEqualTo(priceBefore);
	}

	/** 음성 검증: 건수 단언이 실제로 어긋남을 잡는지 확인하고, 재적재가 시드와 같게 되돌리는지 확인한다. */
	@Test
	void countAssertionDetectsDriftAndReloadRestores() {
		Map<String, Long> expected = SeedFixture.expectedCounts();
		this.jdbc.update(
				"DELETE FROM catalog.store_product WHERE ctid IN (SELECT ctid FROM catalog.store_product LIMIT 1)");
		this.jdbc.update("UPDATE catalog.product SET price = price + 1 WHERE id = 'P-1023'");
		assertThat(this.loader.counts()).isNotEqualTo(expected);
		this.loader.load();
		assertThat(this.loader.counts()).isEqualTo(expected);
		Integer seedPrice = SeedFixture.products()
			.stream()
			.filter((p) -> "P-1023".equals(p.get("id")))
			.map((p) -> ((Number) p.get("price")).intValue())
			.findFirst()
			.orElseThrow();
		assertThat(this.jdbc.queryForObject("SELECT price FROM catalog.product WHERE id = 'P-1023'", Integer.class))
			.isEqualTo(seedPrice);
	}

	/** jar 내장 시드(classpath:seed/, SEED_DIR 미지정 시 사용)가 정본 파일과 바이트 단위로 같다. */
	@Test
	void bundledClasspathSeedIsIdenticalToSourceFiles() throws IOException {
		List<Path> files;
		try (Stream<Path> s = Files.list(SeedFixture.dir())) {
			files = s.filter((p) -> p.toString().endsWith(".json")).toList();
		}
		assertThat(files).hasSize(8);
		for (Path file : files) {
			ClassPathResource bundled = new ClassPathResource("seed/" + file.getFileName());
			assertThat(bundled.exists()).as(file.getFileName().toString()).isTrue();
			try (InputStream in = bundled.getInputStream()) {
				assertThat(in.readAllBytes()).as(file.getFileName().toString()).isEqualTo(Files.readAllBytes(file));
			}
		}
	}

}
