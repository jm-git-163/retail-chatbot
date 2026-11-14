package com.moa.retail.catalog.support;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * 계약(catalog.yaml)과 생성 문서(/v3/api-docs)를 비교해 차이 목록을 돌려준다. 비교 대상: 경로·메서드·operationId, 파라미터(name·in·
 * required·type·format·minimum·maximum·default·enum), 응답 코드·미디어 타입·스키마 참조, components.schemas 의 속성 이름·required·
 * 속성 type·format·enum·nullable·items. $ref 는 풀어서 비교한다(계약은 DocType 을 $ref 로, 생성 문서는 인라인 enum 으로 둘 수 있음).
 * format: 계약에 있으면 같아야 하고, 계약에 없을 때 생성 문서의 int32·int64 는 허용(Java 정수 타입 표기).
 */
@SuppressWarnings("unchecked")
public final class ContractComparator {

	private static final Set<String> METHODS = Set.of("get", "put", "post", "delete", "patch", "head", "options");

	private ContractComparator() {
	}

	public static List<String> compare(Map<String, Object> contract, Map<String, Object> generated) {
		List<String> diffs = new ArrayList<>();
		comparePaths(contract, generated, diffs);
		compareSchemas(contract, generated, diffs);
		return diffs;
	}

	private static void comparePaths(Map<String, Object> c, Map<String, Object> g, List<String> diffs) {
		Map<String, Object> cPaths = map(c.get("paths"));
		Map<String, Object> gPaths = map(g.get("paths"));
		for (String path : union(cPaths.keySet(), gPaths.keySet())) {
			if (!cPaths.containsKey(path)) {
				diffs.add("생성 문서에만 있는 경로: " + path);
				continue;
			}
			if (!gPaths.containsKey(path)) {
				diffs.add("구현에 없는 경로: " + path);
				continue;
			}
			Map<String, Object> cOps = map(cPaths.get(path));
			Map<String, Object> gOps = map(gPaths.get(path));
			for (String method : union(cOps.keySet(), gOps.keySet())) {
				if (!METHODS.contains(method)) {
					continue;
				}
				String where = method.toUpperCase() + " " + path;
				if (!cOps.containsKey(method) || !gOps.containsKey(method)) {
					diffs.add(where + ": 메서드 불일치(계약=" + cOps.containsKey(method) + ", 구현=" + gOps.containsKey(method) + ")");
					continue;
				}
				compareOperation(where, c, map(cOps.get(method)), g, map(gOps.get(method)), diffs);
			}
		}
	}

	private static void compareOperation(String where, Map<String, Object> cRoot, Map<String, Object> cOp,
			Map<String, Object> gRoot, Map<String, Object> gOp, List<String> diffs) {
		eq(diffs, where + " operationId", cOp.get("operationId"), gOp.get("operationId"));
		Map<String, Map<String, Object>> cParams = params(cRoot, cOp);
		Map<String, Map<String, Object>> gParams = params(gRoot, gOp);
		for (String key : union(cParams.keySet(), gParams.keySet())) {
			if (!cParams.containsKey(key) || !gParams.containsKey(key)) {
				diffs.add(where + " 파라미터 " + key + ": 계약=" + cParams.containsKey(key) + ", 구현=" + gParams.containsKey(key));
				continue;
			}
			Map<String, Object> cp = cParams.get(key);
			Map<String, Object> gp = gParams.get(key);
			eq(diffs, where + " 파라미터 " + key + " required", bool(cp.get("required")), bool(gp.get("required")));
			compareSchema(where + " 파라미터 " + key, cRoot, map(cp.get("schema")), gRoot, map(gp.get("schema")), diffs);
		}
		Map<String, Object> cResp = map(cOp.get("responses"));
		Map<String, Object> gResp = map(gOp.get("responses"));
		eq(diffs, where + " 응답 코드", new TreeSet<>(cResp.keySet()), new TreeSet<>(gResp.keySet()));
		for (String code : cResp.keySet()) {
			if (!gResp.containsKey(code)) {
				continue;
			}
			Map<String, Object> cr = deref(cRoot, cResp.get(code));
			Map<String, Object> gr = deref(gRoot, gResp.get(code));
			Map<String, Object> cContent = map(cr.get("content"));
			Map<String, Object> gContent = map(gr.get("content"));
			eq(diffs, where + " " + code + " 미디어 타입", new TreeSet<>(cContent.keySet()), new TreeSet<>(gContent.keySet()));
			for (String media : cContent.keySet()) {
				if (gContent.containsKey(media)) {
					eq(diffs, where + " " + code + " 스키마", schemaSignature(map(map(cContent.get(media)).get("schema"))),
							schemaSignature(map(map(gContent.get(media)).get("schema"))));
				}
			}
		}
	}

	private static void compareSchemas(Map<String, Object> c, Map<String, Object> g, List<String> diffs) {
		Map<String, Object> cSchemas = map(map(c.get("components")).get("schemas"));
		Map<String, Object> gSchemas = map(map(g.get("components")).get("schemas"));
		for (String name : union(cSchemas.keySet(), gSchemas.keySet())) {
			Map<String, Object> cs = map(cSchemas.get(name));
			if (!gSchemas.containsKey(name)) {
				// 계약의 enum 전용 스키마(DocType 등)는 생성 문서에서 인라인일 수 있다 — 사용처 속성 비교에서 enum 을 확인한다
				if (cs.containsKey("enum") && !"object".equals(cs.get("type"))) {
					continue;
				}
				diffs.add("구현에 없는 스키마: " + name);
				continue;
			}
			if (!cSchemas.containsKey(name)) {
				diffs.add("생성 문서에만 있는 스키마: " + name);
				continue;
			}
			Map<String, Object> gs = map(gSchemas.get(name));
			Map<String, Object> cProps = map(cs.get("properties"));
			Map<String, Object> gProps = map(gs.get("properties"));
			eq(diffs, "스키마 " + name + " 속성", new TreeSet<>(cProps.keySet()), new TreeSet<>(gProps.keySet()));
			eq(diffs, "스키마 " + name + " required", new TreeSet<>(list(cs.get("required"))),
					new TreeSet<>(list(gs.get("required"))));
			for (String prop : cProps.keySet()) {
				if (gProps.containsKey(prop)) {
					compareSchema("스키마 " + name + "." + prop, c, map(cProps.get(prop)), g, map(gProps.get(prop)), diffs);
				}
			}
		}
	}

	private static void compareSchema(String where, Map<String, Object> cRoot, Map<String, Object> cRaw,
			Map<String, Object> gRoot, Map<String, Object> gRaw, List<String> diffs) {
		// 객체 스키마 참조는 이름으로 비교
		if (isObjectRef(cRoot, cRaw) || isObjectRef(gRoot, gRaw)) {
			eq(diffs, where + " $ref", refName(cRaw), refName(gRaw));
			return;
		}
		Map<String, Object> cs = deref(cRoot, cRaw);
		Map<String, Object> gs = deref(gRoot, gRaw);
		eq(diffs, where + " type", cs.get("type"), gs.get("type"));
		Object cf = cs.get("format");
		Object gf = gs.get("format");
		if (cf != null || !(gf == null || "int32".equals(gf) || "int64".equals(gf))) {
			eq(diffs, where + " format", cf, gf);
		}
		eq(diffs, where + " minimum", num(cs.get("minimum")), num(gs.get("minimum")));
		eq(diffs, where + " maximum", num(cs.get("maximum")), num(gs.get("maximum")));
		eq(diffs, where + " default", str(cs.get("default")), str(gs.get("default")));
		eq(diffs, where + " enum", strSet(cs.get("enum")), strSet(gs.get("enum")));
		eq(diffs, where + " nullable", bool(cs.get("nullable")), bool(gs.get("nullable")));
		if (cs.containsKey("items") || gs.containsKey("items")) {
			compareSchema(where + "[]", cRoot, map(cs.get("items")), gRoot, map(gs.get("items")), diffs);
		}
	}

	private static boolean isObjectRef(Map<String, Object> root, Map<String, Object> schema) {
		if (!schema.containsKey("$ref")) {
			return false;
		}
		return "object".equals(deref(root, schema).get("type")) || deref(root, schema).containsKey("properties");
	}

	private static String schemaSignature(Map<String, Object> schema) {
		if (schema.containsKey("$ref")) {
			return "ref:" + refName(schema);
		}
		if ("array".equals(schema.get("type"))) {
			return "array<" + schemaSignature(map(schema.get("items"))) + ">";
		}
		return String.valueOf(schema.get("type"));
	}

	private static Map<String, Map<String, Object>> params(Map<String, Object> root, Map<String, Object> op) {
		Map<String, Map<String, Object>> out = new TreeMap<>();
		for (Object p : list(op.get("parameters"))) {
			Map<String, Object> param = deref(root, p);
			out.put(param.get("in") + ":" + param.get("name"), param);
		}
		return out;
	}

	private static Map<String, Object> deref(Map<String, Object> root, Object node) {
		Map<String, Object> m = map(node);
		int guard = 0;
		while (m.containsKey("$ref") && guard++ < 10) {
			String ref = (String) m.get("$ref");
			Object cur = root;
			for (String part : ref.substring(2).split("/")) {
				cur = map(cur).get(part);
			}
			m = map(cur);
		}
		return m;
	}

	private static String refName(Map<String, Object> schema) {
		Object ref = schema.get("$ref");
		return (ref == null) ? null : ref.toString().substring(ref.toString().lastIndexOf('/') + 1);
	}

	private static void eq(List<String> diffs, String what, Object contract, Object generated) {
		if (!Objects.equals(contract, generated)) {
			diffs.add(what + ": 계약=" + contract + ", 구현=" + generated);
		}
	}

	private static Set<String> union(Set<String> a, Set<String> b) {
		Set<String> s = new TreeSet<>(a);
		s.addAll(b);
		return s;
	}

	private static Map<String, Object> map(Object o) {
		return (o instanceof Map) ? (Map<String, Object>) o : Map.of();
	}

	private static List<Object> list(Object o) {
		return (o instanceof List) ? (List<Object>) o : List.of();
	}

	private static boolean bool(Object o) {
		return Boolean.TRUE.equals(o);
	}

	private static String num(Object o) {
		return (o == null) ? null : new java.math.BigDecimal(o.toString()).stripTrailingZeros().toPlainString();
	}

	private static String str(Object o) {
		return (o == null) ? null : o.toString();
	}

	private static Set<String> strSet(Object o) {
		if (o == null) {
			return null;
		}
		Set<String> s = new TreeSet<>();
		list(o).forEach((v) -> s.add(String.valueOf(v)));
		return s;
	}

}
