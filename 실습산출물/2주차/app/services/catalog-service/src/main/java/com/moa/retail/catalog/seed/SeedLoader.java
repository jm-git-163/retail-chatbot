package com.moa.retail.catalog.seed;

import java.io.IOException;
import java.io.InputStream;
import java.sql.Array;
import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.moa.retail.catalog.seed.SeedModels.SeedBrand;
import com.moa.retail.catalog.seed.SeedModels.SeedCategory;
import com.moa.retail.catalog.seed.SeedModels.SeedPolicyDoc;
import com.moa.retail.catalog.seed.SeedModels.SeedProduct;
import com.moa.retail.catalog.seed.SeedModels.SeedPromotion;
import com.moa.retail.catalog.seed.SeedModels.SeedStore;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import org.springframework.core.io.Resource;
import org.springframework.core.io.ResourceLoader;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 시드 JSON → catalog 스키마 멱등 적재.
 * <ul>
 * <li>본 테이블(category·brand·product·promotion·store·policy_doc): {@code INSERT … ON CONFLICT (id) DO UPDATE}
 * (upsert)</li>
 * <li>연결 테이블(product_pair·promotion_product·store_product): 시드에 있는 부모 ID 의 행을 지우고 다시 넣는다(시드와 같게 맞춤)</li>
 * <li>한 트랜잭션 — 중간 실패 시 전부 롤백. 시드에 없는 기존 행은 지우지 않는다(시드가 정본이지만 운영 데이터 보호)</li>
 * </ul>
 * 컬럼 대응은 W1-P3-02 검사기(check_data.py inserts)와 같다. policy_doc.clause_count = clauses 수, 브랜드 가이드는 0.
 */
@Component
public class SeedLoader {

	private static final Logger log = LoggerFactory.getLogger(SeedLoader.class);

	public static final List<String> TABLES = List.of("category", "brand", "product", "product_pair", "promotion",
			"promotion_product", "store", "store_product", "policy_doc");

	private final JdbcTemplate jdbc;

	private final TransactionTemplate tx;

	private final ObjectMapper mapper;

	private final ResourceLoader resources;

	private final SeedProperties properties;

	public SeedLoader(JdbcTemplate jdbc, TransactionTemplate tx, ObjectMapper mapper, ResourceLoader resources,
			SeedProperties properties) {
		this.jdbc = jdbc;
		this.tx = tx;
		this.mapper = mapper;
		this.resources = resources;
		this.properties = properties;
	}

	/** 설정된 위치(SEED_DIR 또는 classpath:seed/)에서 적재하고 테이블별 건수를 돌려준다. */
	public Map<String, Long> load() {
		String location = this.properties.location();
		List<SeedCategory> categories = read(location, "categories.json", new TypeReference<>() {
		});
		List<SeedBrand> brands = read(location, "brands.json", new TypeReference<>() {
		});
		List<SeedProduct> products = read(location, "products.json", new TypeReference<>() {
		});
		List<SeedPromotion> promotions = read(location, "promotions.json", new TypeReference<>() {
		});
		List<SeedStore> stores = read(location, "stores.json", new TypeReference<>() {
		});
		List<SeedPolicyDoc> docs = new ArrayList<>(read(location, "policy_docs.json", new TypeReference<>() {
		}));
		docs.add(read(location, "brand_guide.json", new TypeReference<SeedPolicyDoc>() {
		}));

		this.tx.executeWithoutResult((status) -> {
			upsertCategories(categories);
			upsertBrands(brands);
			upsertProducts(products);
			replacePairs(products);
			upsertPromotions(promotions);
			replacePromotionTargets(promotions);
			upsertStores(stores);
			replaceStoreProducts(stores);
			upsertPolicyDocs(docs);
		});

		Map<String, Long> counts = counts();
		log.info("시드 적재 완료 source={} counts={}", location, counts);
		return counts;
	}

	/** catalog 테이블별 현재 행 수. */
	public Map<String, Long> counts() {
		Map<String, Long> counts = new LinkedHashMap<>();
		for (String table : TABLES) {
			counts.put(table, this.jdbc.queryForObject("SELECT count(*) FROM catalog." + table, Long.class));
		}
		return counts;
	}

	private <T> T read(String location, String file, TypeReference<T> type) {
		Resource resource = this.resources.getResource(location + file);
		if (!resource.exists()) {
			throw new IllegalStateException("시드 파일이 없습니다: " + location + file + " (SEED_DIR 확인)");
		}
		try (InputStream in = resource.getInputStream()) {
			return this.mapper.readValue(in, type);
		}
		catch (IOException ex) {
			throw new IllegalStateException("시드 파일을 읽지 못했습니다: " + location + file, ex);
		}
	}

	private void upsertCategories(List<SeedCategory> rows) {
		// parent_id 자기 참조 FK: 먼저 parent 없이 넣고 다음에 parent_id 를 채운다(입력 순서와 무관)
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.category (id, name, group_name, parent_id) VALUES (?, ?, ?, NULL)
				ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, group_name = EXCLUDED.group_name
				""", rows, rows.size(), (ps, c) -> {
			ps.setString(1, c.id());
			ps.setString(2, c.name());
			ps.setString(3, c.groupName());
		});
		this.jdbc.batchUpdate("UPDATE catalog.category SET parent_id = ? WHERE id = ?", rows, rows.size(), (ps, c) -> {
			ps.setString(1, c.parentId());
			ps.setString(2, c.id());
		});
	}

	private void upsertBrands(List<SeedBrand> rows) {
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.brand (id, name, description) VALUES (?, ?, ?)
				ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, description = EXCLUDED.description
				""", rows, rows.size(), (ps, b) -> {
			ps.setString(1, b.id());
			ps.setString(2, b.name());
			ps.setString(3, b.description());
		});
	}

	private void upsertProducts(List<SeedProduct> rows) {
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.product
				  (id, name, description, price, category_id, brand_id, material, materials, colors, tags, image_url)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
				ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, description = EXCLUDED.description,
				  price = EXCLUDED.price, category_id = EXCLUDED.category_id, brand_id = EXCLUDED.brand_id,
				  material = EXCLUDED.material, materials = EXCLUDED.materials, colors = EXCLUDED.colors,
				  tags = EXCLUDED.tags, image_url = EXCLUDED.image_url
				""", rows, rows.size(), (ps, p) -> {
			ps.setString(1, p.id());
			ps.setString(2, p.name());
			ps.setString(3, p.description());
			ps.setInt(4, p.price());
			ps.setString(5, p.categoryId());
			ps.setString(6, p.brandId());
			ps.setString(7, p.material());
			ps.setArray(8, textArray(ps, p.materials()));
			ps.setArray(9, textArray(ps, p.colors()));
			ps.setArray(10, textArray(ps, p.tags()));
			ps.setString(11, p.imageUrl());
		});
	}

	private void replacePairs(List<SeedProduct> products) {
		List<String[]> pairs = new ArrayList<>();
		for (SeedProduct p : products) {
			for (String q : nullSafe(p.pairsWith())) {
				pairs.add(new String[] { p.id(), q });
			}
		}
		deleteWhereIn("product_pair", "product_id", products.stream().map(SeedProduct::id).toList());
		this.jdbc.batchUpdate("INSERT INTO catalog.product_pair (product_id, paired_product_id) VALUES (?, ?)", pairs,
				Math.max(1, pairs.size()), (ps, r) -> {
					ps.setString(1, r[0]);
					ps.setString(2, r[1]);
				});
	}

	private void upsertPromotions(List<SeedPromotion> rows) {
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.promotion
				  (id, name, discount_type, discount_value, starts_on, ends_on, channel, stackable, conditions)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
				ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, discount_type = EXCLUDED.discount_type,
				  discount_value = EXCLUDED.discount_value, starts_on = EXCLUDED.starts_on, ends_on = EXCLUDED.ends_on,
				  channel = EXCLUDED.channel, stackable = EXCLUDED.stackable, conditions = EXCLUDED.conditions
				""", rows, rows.size(), (ps, p) -> {
			ps.setString(1, p.id());
			ps.setString(2, p.name());
			ps.setString(3, p.discountType());
			ps.setInt(4, p.discountValue());
			ps.setObject(5, p.startsOn());
			ps.setObject(6, p.endsOn());
			ps.setString(7, p.channel());
			ps.setBoolean(8, Boolean.TRUE.equals(p.stackable()));
			ps.setString(9, p.conditions());
		});
	}

	private void replacePromotionTargets(List<SeedPromotion> promotions) {
		List<String[]> targets = new ArrayList<>();
		for (SeedPromotion p : promotions) {
			nullSafe(p.productIds()).forEach((id) -> targets.add(new String[] { p.id(), id, null }));
			nullSafe(p.categoryIds()).forEach((id) -> targets.add(new String[] { p.id(), null, id }));
		}
		deleteWhereIn("promotion_product", "promotion_id", promotions.stream().map(SeedPromotion::id).toList());
		this.jdbc.batchUpdate(
				"INSERT INTO catalog.promotion_product (promotion_id, product_id, category_id) VALUES (?, ?, ?)", targets,
				Math.max(1, targets.size()), (ps, r) -> {
					ps.setString(1, r[0]);
					ps.setString(2, r[1]);
					ps.setString(3, r[2]);
				});
	}

	private void upsertStores(List<SeedStore> rows) {
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.store (id, name, region) VALUES (?, ?, ?)
				ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, region = EXCLUDED.region
				""", rows, rows.size(), (ps, s) -> {
			ps.setString(1, s.id());
			ps.setString(2, s.name());
			ps.setString(3, s.region());
		});
	}

	private void replaceStoreProducts(List<SeedStore> stores) {
		List<String[]> links = new ArrayList<>();
		for (SeedStore s : stores) {
			nullSafe(s.productIds()).forEach((id) -> links.add(new String[] { s.id(), id }));
		}
		deleteWhereIn("store_product", "store_id", stores.stream().map(SeedStore::id).toList());
		this.jdbc.batchUpdate("INSERT INTO catalog.store_product (store_id, product_id) VALUES (?, ?)", links,
				Math.max(1, links.size()), (ps, r) -> {
					ps.setString(1, r[0]);
					ps.setString(2, r[1]);
				});
	}

	private void upsertPolicyDocs(List<SeedPolicyDoc> rows) {
		this.jdbc.batchUpdate("""
				INSERT INTO catalog.policy_doc (id, title, doc_type, valid_from, source, clause_count, tags)
				VALUES (?, ?, ?, ?, ?, ?, ?)
				ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, doc_type = EXCLUDED.doc_type,
				  valid_from = EXCLUDED.valid_from, source = EXCLUDED.source, clause_count = EXCLUDED.clause_count,
				  tags = EXCLUDED.tags
				""", rows, rows.size(), (ps, d) -> {
			ps.setString(1, d.id());
			ps.setString(2, d.title());
			ps.setString(3, d.docType());
			ps.setObject(4, d.validFrom());
			ps.setString(5, d.source());
			ps.setInt(6, nullSafe(d.clauses()).size());
			ps.setArray(7, textArray(ps, d.tags()));
		});
	}

	private void deleteWhereIn(String table, String column, List<String> ids) {
		this.jdbc.update((con) -> {
			PreparedStatement ps = con
				.prepareStatement("DELETE FROM catalog." + table + " WHERE " + column + " = ANY (?)");
			ps.setArray(1, con.createArrayOf("text", ids.toArray()));
			return ps;
		});
	}

	private static Array textArray(PreparedStatement ps, List<String> values) throws SQLException {
		return ps.getConnection().createArrayOf("text", nullSafe(values).toArray());
	}

	private static <T> List<T> nullSafe(List<T> values) {
		return (values != null) ? values : List.of();
	}

}
