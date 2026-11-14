package com.moa.retail.catalog;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

import com.moa.retail.catalog.support.ContractComparator;
import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;
import tools.jackson.databind.SerializationFeature;
import tools.jackson.databind.json.JsonMapper;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 통합 대조: /v3/api-docs 를 build/contract/catalog-service-openapi.json 으로 저장하고 계약 정본 P3_설계/api/catalog.yaml 과
 * 경로·메서드·파라미터·응답 코드·스키마 필드를 비교한다.
 */
class ContractTest extends IntegrationTestBase {

	static final Path OUTPUT = Path.of("build", "contract", "catalog-service-openapi.json");

	@SuppressWarnings("unchecked")
	static Map<String, Object> contract() throws IOException {
		String file = System.getProperty("test.contract.file");
		assertThat(file).as("시스템 속성 test.contract.file").isNotNull();
		return (Map<String, Object>) new Yaml().load(Files.readString(Path.of(file), StandardCharsets.UTF_8));
	}

	Map<String, Object> generatedAndSave() throws IOException {
		Resp r = get("/v3/api-docs");
		assertThat(r.status()).isEqualTo(200);
		Files.createDirectories(OUTPUT.getParent());
		String pretty = JsonMapper.builder()
			.enable(SerializationFeature.INDENT_OUTPUT)
			.build()
			.writeValueAsString(r.body());
		// 줄 끝 LF 고정(OS 기본 줄바꿈과 무관)
		Files.writeString(OUTPUT, pretty.replace("\r\n", "\n") + "\n", StandardCharsets.UTF_8);
		return r.json();
	}

	@Test
	void generatedOpenApiMatchesContract() throws IOException {
		Map<String, Object> generated = generatedAndSave();
		assertThat(OUTPUT).exists();
		assertThat(String.valueOf(generated.get("openapi"))).startsWith("3.0");
		Map<String, Object> contract = contract();
		List<String> diffs = ContractComparator.compare(contract, generated);
		assertThat(diffs).as("계약 대비 차이").isEmpty();
		// 비교가 실제로 대상을 훑었는지(빈 문서끼리 통과 방지)
		assertThat(((Map<?, ?>) generated.get("paths"))).hasSize(((Map<?, ?>) contract.get("paths")).size()).hasSize(8);
	}

	/** 음성 검증: 계약을 하나씩 바꾸면 비교기가 차이를 잡아야 한다. */
	@Test
	@SuppressWarnings("unchecked")
	void comparatorDetectsContractMutations() throws IOException {
		Map<String, Object> generated = generatedAndSave();
		List<Consumer<Map<String, Object>>> mutations = new ArrayList<>();
		// 1) 파라미터 제거(maxPrice)
		mutations.add((c) -> {
			Map<String, Object> op = (Map<String, Object>) ((Map<String, Object>) ((Map<String, Object>) c.get("paths"))
				.get("/api/catalog/products")).get("get");
			((List<Object>) op.get("parameters")).removeIf((p) -> p instanceof Map && "maxPrice".equals(((Map<?, ?>) p).get("name")));
		});
		// 2) 응답 코드 변경(404 → 410)
		mutations.add((c) -> {
			Map<String, Object> op = (Map<String, Object>) ((Map<String, Object>) ((Map<String, Object>) c.get("paths"))
				.get("/api/catalog/products/{productId}")).get("get");
			Map<String, Object> responses = (Map<String, Object>) op.get("responses");
			responses.put("410", responses.remove("404"));
		});
		// 3) 필수 필드 추가(Product.brand_id)
		mutations.add((c) -> schema(c, "Product").put("required", List.of("id", "name", "price", "category_id", "brand_id")));
		// 4) size 최대값 변경(100 → 50)
		mutations.add((c) -> ((Map<String, Object>) ((Map<String, Object>) ((Map<String, Object>) ((Map<String, Object>) c
			.get("components")).get("parameters")).get("Size")).get("schema")).put("maximum", 50));
		// 5) 속성 이름 변경(Promotion.stackable → stackable_flag)
		mutations.add((c) -> {
			Map<String, Object> props = (Map<String, Object>) schema(c, "Promotion").get("properties");
			props.put("stackable_flag", props.remove("stackable"));
		});
		// 6) enum 값 추가(DocType + faq)
		mutations.add((c) -> schema(c, "DocType").put("enum", List.of("policy", "brand_guide", "faq")));
		for (int i = 0; i < mutations.size(); i++) {
			Map<String, Object> mutated = contract();
			mutations.get(i).accept(mutated);
			assertThat(ContractComparator.compare(mutated, generated)).as("변형 " + (i + 1)).isNotEmpty();
		}
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> schema(Map<String, Object> c, String name) {
		return (Map<String, Object>) ((Map<String, Object>) ((Map<String, Object>) c.get("components")).get("schemas"))
			.get(name);
	}

}
