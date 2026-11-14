package com.moa.retail.chat;

import java.io.InputStream;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.moa.retail.chat.support.IntegrationTestBase;
import com.moa.retail.chat.support.SseClient;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * springdoc `/v3/api-docs` 를 build/contract/chat-service-openapi.json 으로 저장하고(오케스트레이터 대조용),
 * 계약 chat.yaml 과 경로·메서드·파라미터·응답 코드·스키마 필드를 스스로 한 번 대조한다.
 */
class OpenApiContractTest extends IntegrationTestBase {

	private static final JsonMapper JSON = JsonMapper.builder().build();

	/** 서비스 폴더 기준 계약 위치(실습산출물/1주차/P3_설계/api/chat.yaml). */
	private static final Path CONTRACT = Path.of("..", "..", "..", "P3_설계", "api", "chat.yaml");

	private JsonNode fetchAndSave() throws Exception {
		HttpResponse<String> response = SseClient.get(this.port, "/v3/api-docs");
		assertThat(response.statusCode()).isEqualTo(200);
		JsonNode doc = JSON.readTree(response.body());
		Path out = Path.of("build", "contract", "chat-service-openapi.json");
		Files.createDirectories(out.getParent());
		Files.writeString(out, JSON.writerWithDefaultPrettyPrinter().writeValueAsString(doc), StandardCharsets.UTF_8);
		return doc;
	}

	@Test
	void api_docs를_저장하고_계약의_경로와_응답_코드를_모두_가진다() throws Exception {
		JsonNode doc = fetchAndSave();
		assertThat(doc.get("openapi").asString()).startsWith("3.0");
		assertThat(Files.exists(Path.of("build", "contract", "chat-service-openapi.json"))).isTrue();

		assertThat(codes(doc, "/api/chat/stream", "post")).containsExactly("200", "400", "500");
		assertThat(codes(doc, "/api/chat/conversations", "get")).containsExactly("200", "400");
		assertThat(codes(doc, "/api/chat/conversations/{conversationId}/messages", "get")).containsExactly("200",
				"404");
		assertThat(codes(doc, "/api/chat/feedback", "get")).containsExactly("200", "400");
		assertThat(codes(doc, "/api/chat/feedback", "post")).containsExactly("201", "400", "404");
		assertThat(codes(doc, "/api/chat/feedback/stats", "get")).containsExactly("200", "400");
		assertThat(doc.at("/paths/~1api~1chat~1stream/post/responses/200/content").has("text/event-stream")).isTrue();
	}

	@Test
	void 계약_chat_yaml과_스스로_대조한다() throws Exception {
		assumeTrue(Files.exists(CONTRACT), "chat.yaml 을 찾지 못함: " + CONTRACT.toAbsolutePath());
		JsonNode doc = fetchAndSave();
		Map<String, Object> contract;
		try (InputStream in = Files.newInputStream(CONTRACT)) {
			contract = new Yaml().load(in);
		}
		JsonNode c = JSON.valueToTree(contract);
		List<String> diffs = new ArrayList<>();

		Set<String> contractOps = new TreeSet<>();
		c.get("paths").properties().forEach((p) -> p.getValue().properties().forEach((m) -> {
			if (Set.of("get", "post", "put", "delete", "patch").contains(m.getKey())) {
				contractOps.add(m.getKey() + " " + p.getKey());
			}
		}));
		Set<String> implOps = new TreeSet<>();
		doc.get("paths").properties().forEach((p) -> p.getValue().properties().forEach((m) -> implOps.add(m.getKey() + " " + p.getKey())));
		if (!contractOps.equals(implOps)) {
			diffs.add("operations contract=" + contractOps + " impl=" + implOps);
		}

		for (String op : contractOps) {
			String method = op.substring(0, op.indexOf(' '));
			String path = op.substring(op.indexOf(' ') + 1);
			JsonNode co = c.get("paths").get(path).get(method);
			JsonNode io = doc.get("paths").get(path).get(method);
			if (io == null) {
				continue;
			}
			Set<String> cParams = new TreeSet<>();
			for (JsonNode p : co.path("parameters")) {
				JsonNode resolved = p.has("$ref") ? resolve(c, p.get("$ref").asString()) : p;
				cParams.add(resolved.get("in").asString() + ":" + resolved.get("name").asString() + ":"
						+ resolved.path("required").asBoolean(false));
			}
			Set<String> iParams = new TreeSet<>();
			for (JsonNode p : io.path("parameters")) {
				iParams.add(p.get("in").asString() + ":" + p.get("name").asString() + ":"
						+ p.path("required").asBoolean(false));
			}
			if (!cParams.equals(iParams)) {
				diffs.add(op + " params contract=" + cParams + " impl=" + iParams);
			}
			Set<String> cCodes = new TreeSet<>();
			co.get("responses").properties().forEach((e) -> cCodes.add(e.getKey()));
			Set<String> iCodes = new TreeSet<>();
			io.get("responses").properties().forEach((e) -> iCodes.add(e.getKey()));
			if (!cCodes.equals(iCodes)) {
				diffs.add(op + " responses contract=" + cCodes + " impl=" + iCodes);
			}
			if (operationId(co) != null && !operationId(co).equals(operationId(io))) {
				diffs.add(op + " operationId contract=" + operationId(co) + " impl=" + operationId(io));
			}
		}

		// 경로에서 쓰는 스키마의 필드·필수 항목(allOf 는 펼쳐서 비교)
		for (String schema : List.of("ChatRequest", "ConversationPage", "Conversation", "Message", "Citation",
				"ProductCard", "FeedbackRequest", "Feedback", "FeedbackItem", "FeedbackPage", "FeedbackStat",
				"Problem")) {
			JsonNode cs = flatten(c, c.at("/components/schemas/" + schema));
			JsonNode is = flatten(doc, doc.at("/components/schemas/" + schema));
			if (is.isMissingNode()) {
				diffs.add("schema " + schema + " 없음");
				continue;
			}
			if (!names(cs.get("properties")).equals(names(is.get("properties")))) {
				diffs.add("schema " + schema + " properties contract=" + names(cs.get("properties")) + " impl="
						+ names(is.get("properties")));
			}
			if (!values(cs.get("required")).equals(values(is.get("required")))) {
				diffs.add("schema " + schema + " required contract=" + values(cs.get("required")) + " impl="
						+ values(is.get("required")));
			}
		}
		assertThat(diffs).as("chat.yaml 과의 차이").isEmpty();
	}

	private static String operationId(JsonNode op) {
		return op.hasNonNull("operationId") ? op.get("operationId").asString() : null;
	}

	private static List<String> codes(JsonNode doc, String path, String method) {
		List<String> codes = new ArrayList<>();
		doc.path("paths").path(path).path(method).path("responses").properties().forEach((e) -> codes.add(e.getKey()));
		return codes.stream().sorted().toList();
	}

	private static JsonNode resolve(JsonNode root, String ref) {
		return root.at(ref.substring(1));
	}

	/** allOf 를 하나의 properties/required 로 합친다. */
	private static JsonNode flatten(JsonNode root, JsonNode schema) {
		if (schema == null || schema.isMissingNode()) {
			return tools.jackson.databind.node.MissingNode.getInstance();
		}
		if (schema.has("$ref")) {
			return flatten(root, resolve(root, schema.get("$ref").asString()));
		}
		if (!schema.has("allOf")) {
			return schema;
		}
		tools.jackson.databind.node.ObjectNode merged = JSON.createObjectNode();
		tools.jackson.databind.node.ObjectNode props = merged.putObject("properties");
		tools.jackson.databind.node.ArrayNode required = merged.putArray("required");
		for (JsonNode part : schema.get("allOf")) {
			JsonNode p = flatten(root, part);
			if (p.has("properties")) {
				props.setAll((tools.jackson.databind.node.ObjectNode) p.get("properties"));
			}
			for (JsonNode r : p.path("required")) {
				required.add(r.asString());
			}
		}
		return merged;
	}

	private static Set<String> names(JsonNode node) {
		Set<String> out = new TreeSet<>();
		if (node != null) {
			node.properties().forEach((e) -> out.add(e.getKey()));
		}
		return out;
	}

	private static Set<String> values(JsonNode node) {
		Set<String> out = new TreeSet<>();
		if (node != null) {
			node.forEach((v) -> out.add(v.asString()));
		}
		return out;
	}

}
