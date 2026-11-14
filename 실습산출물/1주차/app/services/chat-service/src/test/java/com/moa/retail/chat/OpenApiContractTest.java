package com.moa.retail.chat;

import java.io.InputStream;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.support.ContractComparator;
import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;
import com.moa.retail.chat.support.StreamEventContract;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * springdoc `/v3/api-docs` 를 build/contract/chat-service-openapi.json 으로 저장하고(오케스트레이터 대조용),
 * 계약 chat.yaml 과 ContractComparator 로 엄격 대조한다. 비교기가 실제로 차이를 잡는지 계약 사본을 바꿔 음성 검증한다.
 */
@SuppressWarnings("unchecked")
class OpenApiContractTest extends IntegrationTestBase {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	private Map<String, Object> fetchAndSave() throws Exception {
		HttpResponse<String> response = SseClient.get(this.port, "/v3/api-docs");
		assertThat(response.statusCode()).isEqualTo(200);
		JsonNode doc = JSON.readTree(response.body());
		Path out = Path.of("build", "contract", "chat-service-openapi.json");
		Files.createDirectories(out.getParent());
		Files.writeString(out, JSON.writerWithDefaultPrettyPrinter().writeValueAsString(doc), StandardCharsets.UTF_8);
		return JSON.readValue(response.body(), Map.class);
	}

	private static Map<String, Object> contract() throws Exception {
		try (InputStream in = Files.newInputStream(StreamEventContract.CONTRACT)) {
			Map<String, Object> yaml = new Yaml().load(in);
			// 숫자·불리언 표현을 JSON 과 같게 맞추고 깊은 복사를 겸한다
			return JSON.readValue(JSON.writeValueAsString(yaml), Map.class);
		}
	}

	private static Map<String, Object> at(Map<String, Object> root, String... path) {
		Map<String, Object> cur = root;
		for (String p : path) {
			cur = (Map<String, Object>) cur.get(p);
		}
		return cur;
	}

	private static Map<String, Object> mutated(Map<String, Object> base, Consumer<Map<String, Object>> change)
			throws Exception {
		Map<String, Object> copy = JSON.readValue(JSON.writeValueAsString(base), Map.class);
		change.accept(copy);
		return copy;
	}

	@Test
	void api_docs를_저장하고_계약의_경로와_응답_코드를_모두_가진다() throws Exception {
		Map<String, Object> doc = fetchAndSave();
		assertThat((String) doc.get("openapi")).startsWith("3.0");
		assertThat(Files.exists(Path.of("build", "contract", "chat-service-openapi.json"))).isTrue();
		assertThat(at(doc, "paths", "/api/chat/stream", "post", "responses").keySet()).containsExactlyInAnyOrder("200",
				"400", "500");
		assertThat(at(doc, "paths", "/api/chat/feedback", "post", "responses").keySet())
			.containsExactlyInAnyOrder("201", "400", "404");
		assertThat(at(doc, "paths", "/api/chat/stream", "post", "responses", "200", "content"))
			.containsKey("text/event-stream");
	}

	@Test
	void 계약_chat_yaml과_엄격_대조해_차이가_없다() throws Exception {
		assumeTrue(StreamEventContract.available(), "chat.yaml 없음");
		List<String> diffs = ContractComparator.compare(contract(), fetchAndSave());
		assertThat(diffs).as("chat.yaml 과의 차이").isEmpty();
	}

	@Test
	void 비교기는_계약_사본의_변경을_잡아낸다() throws Exception {
		assumeTrue(StreamEventContract.available(), "chat.yaml 없음");
		Map<String, Object> generated = fetchAndSave();
		Map<String, Object> base = contract();
		assertThat(ContractComparator.compare(base, generated)).isEmpty();

		// 1. enum 추가: Message.role 에 system
		List<String> d1 = ContractComparator.compare(mutated(base, (c) -> ((List<Object>) at(c, "components", "schemas",
				"Message", "properties", "role")
			.get("enum")).add("system")), generated);
		assertThat(d1).anyMatch((d) -> d.contains("Message.role enum"));
		// 2. nullable 변경: Message.rating nullable → false
		List<String> d2 = ContractComparator.compare(
				mutated(base, (c) -> at(c, "components", "schemas", "Message", "properties", "rating").put("nullable",
						false)),
				generated);
		assertThat(d2).anyMatch((d) -> d.contains("Message.rating nullable"));
		// 3. 중첩 필드 타입 변경: ProductCard.price(Citation.card → Message.citations[] 안) integer → string
		List<String> d3 = ContractComparator.compare(
				mutated(base, (c) -> at(c, "components", "schemas", "ProductCard", "properties", "price").put("type",
						"string")),
				generated);
		assertThat(d3).anyMatch((d) -> d.contains("ProductCard.price type"));
		// 4. allOf 안쪽(FeedbackItem 의 추가 필드) 타입 변경
		List<String> d4 = ContractComparator.compare(mutated(base, (c) -> {
			List<Object> allOf = (List<Object>) at(c, "components", "schemas", "FeedbackItem").get("allOf");
			Map<String, Object> extra = (Map<String, Object>) allOf.get(1);
			((Map<String, Object>) ((Map<String, Object>) extra.get("properties")).get("message_excerpt")).put("type",
					"integer");
		}), generated);
		assertThat(d4).anyMatch((d) -> d.contains("FeedbackItem.message_excerpt type"));
		// 5. 길이 제약: ChatRequest.message maxLength 2000 → 1000
		List<String> d5 = ContractComparator.compare(
				mutated(base, (c) -> at(c, "components", "schemas", "ChatRequest", "properties", "message")
					.put("maxLength", 1000)),
				generated);
		assertThat(d5).anyMatch((d) -> d.contains("ChatRequest.message maxLength"));
		// 6. 배열 items 참조 변경: Message.citations[] Citation → ProductCard
		List<String> d6 = ContractComparator.compare(mutated(base, (c) -> ((Map<String, Object>) at(c, "components",
				"schemas", "Message", "properties", "citations")
			.get("items")).put("$ref", "#/components/schemas/ProductCard")), generated);
		assertThat(d6).anyMatch((d) -> d.contains("Message.citations[] $ref"));
		// 7. 파라미터 제약: size maximum 100 → 50
		List<String> d7 = ContractComparator.compare(
				mutated(base, (c) -> at(c, "components", "parameters", "Size", "schema").put("maximum", 50)), generated);
		assertThat(d7).anyMatch((d) -> d.contains("파라미터 query:size maximum"));
		// 8. 응답 코드 추가
		List<String> d8 = ContractComparator.compare(mutated(base, (c) -> at(c, "paths", "/api/chat/feedback/stats",
				"get", "responses")
			.put("404", Map.of("description", "x"))), generated);
		assertThat(d8).anyMatch((d) -> d.contains("응답 코드"));
		// 9. Intent enum 값 추가(enum 전용 $ref 스키마)
		List<String> d9 = ContractComparator.compare(
				mutated(base, (c) -> ((List<Object>) at(c, "components", "schemas", "Intent").get("enum")).add("S5")),
				generated);
		assertThat(d9).anyMatch((d) -> d.contains("Intent") && d.contains("enum"));
	}

}
