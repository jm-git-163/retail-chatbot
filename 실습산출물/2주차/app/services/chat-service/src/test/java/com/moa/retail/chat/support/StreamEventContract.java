package com.moa.retail.chat.support;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.networknt.schema.Error;
import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.dialect.OpenApi30;
import org.yaml.snakeyaml.Yaml;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * SSE 이벤트 data(JSON)를 계약 chat.yaml 의 StreamEvent 계열 스키마(AgentEvent·TokenEvent·ResetEvent·CitationEvent·
 * DoneEvent·ErrorEvent)로 검증한다. springdoc 출력에는 이 스키마들이 없어서 실제 직렬화 결과로 판정한다.
 * <ul>
 * <li>json-schema-validator(OpenAPI 3.0 방언: nullable·discriminator 지원)로 type·enum·required·minimum 등을 검사</li>
 * <li>계약에 additionalProperties 가 없어 검증기는 모르는 필드를 허용하므로, 선언되지 않은 필드는 따로 잡는다(재귀)</li>
 * </ul>
 */
public final class StreamEventContract {

	public static final Path CONTRACT = Path.of("..", "..", "..", "P3_설계", "api", "chat.yaml");

	private static final JsonMapper JSON = JsonMapper.builder().build();

	private static final Map<String, String> SCHEMA_BY_EVENT = Map.of("agent", "AgentEvent", "token", "TokenEvent",
			"reset", "ResetEvent", "citation", "CitationEvent", "done", "DoneEvent", "error", "ErrorEvent");

	private static JsonNode contract;

	private static final Map<String, Schema> SCHEMAS = new HashMap<>();

	private StreamEventContract() {
	}

	public static boolean available() {
		return Files.exists(CONTRACT);
	}

	private static synchronized JsonNode contract() {
		if (contract == null) {
			try (InputStream in = Files.newInputStream(CONTRACT)) {
				Map<String, Object> yaml = new Yaml().load(in);
				contract = JSON.valueToTree(yaml);
			}
			catch (IOException ex) {
				throw new IllegalStateException("chat.yaml 을 읽지 못함: " + CONTRACT.toAbsolutePath(), ex);
			}
		}
		return contract;
	}

	private static synchronized Schema schema(String name) {
		return SCHEMAS.computeIfAbsent(name, (n) -> {
			ObjectNode root = JSON.createObjectNode();
			root.putArray("allOf").addObject().put("$ref", "#/components/schemas/" + n);
			root.set("components", contract().get("components"));
			return SchemaRegistry.withDefaultDialect(OpenApi30.getInstance()).getSchema(root);
		});
	}

	/** 위반 목록(비어 있으면 계약 준수). */
	public static List<String> violations(String event, String data) {
		List<String> out = new ArrayList<>();
		String schemaName = SCHEMA_BY_EVENT.get(event);
		if (schemaName == null) {
			out.add("계약에 없는 SSE 이벤트 이름: " + event);
			return out;
		}
		JsonNode node;
		try {
			node = JSON.readTree(data);
		}
		catch (RuntimeException ex) {
			out.add(event + ": data 가 JSON 이 아님");
			return out;
		}
		for (Error error : schema(schemaName).validate(node)) {
			out.add(event + ": " + error.getMessage());
		}
		if (!event.equals(node.path("type").asString(""))) {
			out.add(event + ": type 값이 이벤트 이름과 다름(" + node.path("type").asString("") + ")");
		}
		undeclared(event, node, contract().at("/components/schemas/" + schemaName), out);
		return out;
	}

	private static void undeclared(String where, JsonNode value, JsonNode schema, List<String> out) {
		JsonNode s = deref(schema);
		if (value.isObject()) {
			Map<String, JsonNode> props = properties(s);
			if (props.isEmpty()) {
				return;
			}
			for (String field : value.propertyNames()) {
				if (!props.containsKey(field)) {
					out.add(where + ": 계약에 없는 필드 " + field);
				}
				else {
					undeclared(where + "." + field, value.get(field), props.get(field), out);
				}
			}
		}
		else if (value.isArray() && s.has("items")) {
			for (JsonNode item : value) {
				undeclared(where + "[]", item, s.get("items"), out);
			}
		}
	}

	/** allOf 를 펼친 properties. */
	private static Map<String, JsonNode> properties(JsonNode schema) {
		Map<String, JsonNode> props = new HashMap<>();
		JsonNode s = deref(schema);
		s.path("properties").properties().forEach((e) -> props.put(e.getKey(), e.getValue()));
		for (JsonNode part : s.path("allOf")) {
			props.putAll(properties(part));
		}
		return props;
	}

	private static JsonNode deref(JsonNode schema) {
		JsonNode s = schema;
		Set<String> seen = new LinkedHashSet<>();
		while (s != null && s.has("$ref") && seen.add(s.get("$ref").asString())) {
			s = contract().at(s.get("$ref").asString().substring(1));
		}
		return (s != null) ? s : JSON.missingNode();
	}

}
