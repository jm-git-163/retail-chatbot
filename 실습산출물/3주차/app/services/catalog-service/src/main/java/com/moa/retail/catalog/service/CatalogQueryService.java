package com.moa.retail.catalog.service;

import java.time.Clock;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import jakarta.persistence.EntityManager;
import jakarta.persistence.Query;

import com.moa.retail.catalog.api.dto.Category;
import com.moa.retail.catalog.api.dto.PolicyDoc;
import com.moa.retail.catalog.api.dto.PolicyDocPage;
import com.moa.retail.catalog.api.dto.Product;
import com.moa.retail.catalog.api.dto.ProductPage;
import com.moa.retail.catalog.api.dto.Promotion;
import com.moa.retail.catalog.api.dto.PromotionPage;
import com.moa.retail.catalog.api.dto.Store;
import com.moa.retail.catalog.api.dto.StorePage;
import com.moa.retail.catalog.config.ClockConfig;
import com.moa.retail.catalog.domain.CatalogRepositories.CategoryRepository;
import com.moa.retail.catalog.domain.CatalogRepositories.PolicyDocRepository;
import com.moa.retail.catalog.domain.CatalogRepositories.ProductRepository;
import com.moa.retail.catalog.domain.CatalogRepositories.PromotionRepository;
import com.moa.retail.catalog.domain.CatalogRepositories.PromotionTargetRepository;
import com.moa.retail.catalog.domain.CatalogRepositories.StoreRepository;
import com.moa.retail.catalog.domain.PolicyDocEntity;
import com.moa.retail.catalog.domain.ProductEntity;
import com.moa.retail.catalog.domain.PromotionEntity;
import com.moa.retail.catalog.domain.PromotionTargetEntity;
import com.moa.retail.catalog.domain.StoreEntity;
import com.moa.retail.catalog.web.ApiException;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** catalog 읽기 전용 조회. 정렬은 모두 id 오름차순(페이지 간 순서 고정). */
@Service
@Transactional(readOnly = true)
public class CatalogQueryService {

	/**
	 * 진행 중 판정식(데이터설계서 D-5, 다른 식 금지). :at 은 오프셋이 있는 시각(timestamptz)이고 항상 KST 날짜로 바꿔 비교한다 — DB
	 * 세션 시간대와 무관.
	 */
	static final String ACTIVE_PREDICATE = "p.starts_on <= (CAST(:at AS timestamptz) AT TIME ZONE 'Asia/Seoul')::date"
			+ " AND p.ends_on >= (CAST(:at AS timestamptz) AT TIME ZONE 'Asia/Seoul')::date";

	private final EntityManager em;

	private final ProductRepository products;

	private final PromotionRepository promotions;

	private final PromotionTargetRepository promotionTargets;

	private final CategoryRepository categories;

	private final StoreRepository stores;

	private final PolicyDocRepository policyDocs;

	private final Clock clock;

	public CatalogQueryService(EntityManager em, ProductRepository products, PromotionRepository promotions,
			PromotionTargetRepository promotionTargets, CategoryRepository categories, StoreRepository stores,
			PolicyDocRepository policyDocs, Clock clock) {
		this.em = em;
		this.products = products;
		this.promotions = promotions;
		this.promotionTargets = promotionTargets;
		this.categories = categories;
		this.stores = stores;
		this.policyDocs = policyDocs;
		this.clock = clock;
	}

	// ---- 상품 ----------------------------------------------------------------------------------

	public record ProductCriteria(String q, String categoryId, String material, String color, Integer minPrice,
			Integer maxPrice) {
	}

	public ProductPage searchProducts(ProductCriteria c, int page, int size) {
		StringBuilder where = new StringBuilder(" WHERE 1 = 1");
		Map<String, Object> params = new LinkedHashMap<>();
		if (hasText(c.q())) {
			where.append(" AND (p.name ILIKE :kw ESCAPE '\\' OR p.description ILIKE :kw ESCAPE '\\')");
			params.put("kw", "%" + escapeLike(c.q().trim()) + "%");
		}
		if (hasText(c.categoryId())) {
			where.append(" AND p.category_id = :categoryId");
			params.put("categoryId", c.categoryId().trim());
		}
		if (hasText(c.material())) {
			// 정규화 소재 배열 포함(GIN ix_product_materials) — 데이터설계서 §2.1 F8
			where.append(" AND p.materials @> ARRAY[CAST(:material AS text)]");
			params.put("material", c.material().trim());
		}
		if (hasText(c.color())) {
			// 색상은 부분 일치(예: '베이지' → '라이트베이지'도 포함). 확인 필요: 계약에 일치 방식 규정 없음
			where.append(" AND EXISTS (SELECT 1 FROM unnest(p.colors) AS col(v) WHERE col.v ILIKE :color ESCAPE '\\')");
			params.put("color", "%" + escapeLike(c.color().trim()) + "%");
		}
		if (c.minPrice() != null) {
			where.append(" AND p.price >= :minPrice");
			params.put("minPrice", c.minPrice());
		}
		if (c.maxPrice() != null) {
			where.append(" AND p.price <= :maxPrice");
			params.put("maxPrice", c.maxPrice());
		}
		long total = count("SELECT count(*) FROM catalog.product p" + where, params);
		List<ProductEntity> rows = page("SELECT p.* FROM catalog.product p" + where + " ORDER BY p.id",
				ProductEntity.class, params, page, size, total);
		return new ProductPage(rows.stream().map(CatalogQueryService::toProduct).toList(), page, size, total);
	}

	public Product getProduct(String productId) {
		return this.products.findById(productId)
			.map(CatalogQueryService::toProduct)
			.orElseThrow(() -> ApiException.notFound("상품 '" + productId + "' 이(가) 없습니다"));
	}

	// ---- 프로모션 -------------------------------------------------------------------------------

	/** 채널 필터: online·store 는 그 채널에서 쓸 수 있는 것(전용 + all), all 은 두 채널 공통(channel='all')만. */
	static List<String> channelsFor(String channel) {
		return switch (channel) {
			case "online" -> List.of("online", "all");
			case "store" -> List.of("store", "all");
			case "all" -> List.of("all");
			default -> throw ApiException.badRequest("channel 은 online·store·all 중 하나여야 합니다");
		};
	}

	public PromotionPage listPromotions(String productId, String categoryId, String channel, OffsetDateTime activeAt,
			int page, int size) {
		OffsetDateTime at = (activeAt != null) ? activeAt : OffsetDateTime.now(this.clock);
		StringBuilder where = new StringBuilder(" WHERE ").append(ACTIVE_PREDICATE);
		Map<String, Object> params = new LinkedHashMap<>();
		params.put("at", at);
		if (hasText(channel)) {
			where.append(" AND p.channel IN (:channels)");
			params.put("channels", channelsFor(channel.trim()));
		}
		if (hasText(productId)) {
			// 상품 직접 대상 + 그 상품의 카테고리 대상(그래프 product_promotions 와 같은 범위)
			where.append(" AND EXISTS (SELECT 1 FROM catalog.promotion_product t WHERE t.promotion_id = p.id")
				.append(" AND (t.product_id = :productId OR t.category_id =")
				.append(" (SELECT pr.category_id FROM catalog.product pr WHERE pr.id = :productId)))");
			params.put("productId", productId.trim());
		}
		if (hasText(categoryId)) {
			// 카테고리 직접 대상 + 그 카테고리 상품 직접 대상(그래프 category_promotions 와 같은 범위)
			where.append(" AND EXISTS (SELECT 1 FROM catalog.promotion_product t")
				.append(" LEFT JOIN catalog.product pr ON pr.id = t.product_id WHERE t.promotion_id = p.id")
				.append(" AND (t.category_id = :categoryId OR pr.category_id = :categoryId))");
			params.put("categoryId", categoryId.trim());
		}
		long total = count("SELECT count(*) FROM catalog.promotion p" + where, params);
		List<PromotionEntity> rows = page("SELECT p.* FROM catalog.promotion p" + where + " ORDER BY p.id",
				PromotionEntity.class, params, page, size, total);
		return new PromotionPage(toPromotions(rows, at), page, size, total);
	}

	public Promotion getPromotion(String promotionId) {
		PromotionEntity entity = this.promotions.findById(promotionId)
			.orElseThrow(() -> ApiException.notFound("프로모션 '" + promotionId + "' 이(가) 없습니다"));
		return toPromotions(List.of(entity), OffsetDateTime.now(this.clock)).get(0);
	}

	/** Java 쪽 진행 중 판정 — SQL 판정식(D-5)과 같은 의미: KST 날짜가 [starts_on, ends_on] 안. */
	public static boolean isActive(PromotionEntity p, OffsetDateTime at) {
		LocalDate kstDate = at.atZoneSameInstant(ClockConfig.KST).toLocalDate();
		return !kstDate.isBefore(p.getStartsOn()) && !kstDate.isAfter(p.getEndsOn());
	}

	private List<Promotion> toPromotions(List<PromotionEntity> rows, OffsetDateTime at) {
		if (rows.isEmpty()) {
			return List.of();
		}
		List<PromotionTargetEntity> targets = this.promotionTargets
			.findByPromotionIdIn(rows.stream().map(PromotionEntity::getId).toList());
		List<Promotion> out = new ArrayList<>();
		for (PromotionEntity p : rows) {
			List<String> productIds = targets.stream()
				.filter((t) -> t.getPromotionId().equals(p.getId()) && t.getProductId() != null)
				.map(PromotionTargetEntity::getProductId)
				.sorted()
				.toList();
			List<String> categoryIds = targets.stream()
				.filter((t) -> t.getPromotionId().equals(p.getId()) && t.getCategoryId() != null)
				.map(PromotionTargetEntity::getCategoryId)
				.sorted()
				.toList();
			out.add(new Promotion(p.getId(), p.getName(), p.getDiscountType(), p.getDiscountValue(), p.getStartsOn(),
					p.getEndsOn(), p.getChannel(), p.getStackable(), p.getConditions(), productIds, categoryIds,
					isActive(p, at)));
		}
		return out;
	}

	// ---- 카테고리·매장·정책 문서 -------------------------------------------------------------------

	public List<Category> listCategories() {
		return this.categories.findAll(Sort.by("id"))
			.stream()
			.map((c) -> new Category(c.getId(), c.getName(), c.getParentId()))
			.toList();
	}

	public StorePage listStores(String productId, int page, int size) {
		PageRequest pageable = pageRequest(page, size);
		if (pageable == null) {
			long total = hasText(productId) ? this.stores.findByProductId(productId.trim(), PageRequest.of(0, 1))
				.getTotalElements() : this.stores.count();
			return new StorePage(List.of(), page, size, total);
		}
		Page<StoreEntity> result = hasText(productId) ? this.stores.findByProductId(productId.trim(), pageable)
				: this.stores.findAll(pageable);
		return new StorePage(result.getContent()
			.stream()
			.map((s) -> new Store(s.getId(), s.getName(), s.getRegion(), s.getProductIds().stream().sorted().toList()))
			.toList(), page, size, result.getTotalElements());
	}

	public PolicyDocPage listPolicyDocs(String docType, int page, int size) {
		PageRequest pageable = pageRequest(page, size);
		if (pageable == null) {
			long total = hasText(docType) ? this.policyDocs.findByDocType(docType, PageRequest.of(0, 1))
				.getTotalElements() : this.policyDocs.count();
			return new PolicyDocPage(List.of(), page, size, total);
		}
		Page<PolicyDocEntity> result = hasText(docType) ? this.policyDocs.findByDocType(docType, pageable)
				: this.policyDocs.findAll(pageable);
		return new PolicyDocPage(result.getContent().stream().map(CatalogQueryService::toPolicyDoc).toList(), page,
				size, result.getTotalElements());
	}

	public PolicyDoc getPolicyDoc(String docId) {
		return this.policyDocs.findById(docId)
			.map(CatalogQueryService::toPolicyDoc)
			.orElseThrow(() -> ApiException.notFound("정책 문서 '" + docId + "' 이(가) 없습니다"));
	}

	// ---- 공통 ----------------------------------------------------------------------------------

	/** offset 이 int 범위를 넘으면(JPA setFirstResult 한계) null — 결과는 빈 페이지. */
	private static PageRequest pageRequest(int page, int size) {
		if ((long) page * size > Integer.MAX_VALUE) {
			return null;
		}
		return PageRequest.of(page, size, Sort.by("id"));
	}

	private long count(String sql, Map<String, Object> params) {
		Query query = this.em.createNativeQuery(sql);
		params.forEach(query::setParameter);
		return ((Number) query.getSingleResult()).longValue();
	}

	@SuppressWarnings("unchecked")
	private <T> List<T> page(String sql, Class<T> type, Map<String, Object> params, int page, int size, long total) {
		long offset = (long) page * size;
		if (offset >= total) {
			return List.of();
		}
		Query query = this.em.createNativeQuery(sql + " LIMIT :limit OFFSET :offset", type);
		params.forEach(query::setParameter);
		query.setParameter("limit", size);
		query.setParameter("offset", offset);
		return query.getResultList();
	}

	private static Product toProduct(ProductEntity p) {
		return new Product(p.getId(), p.getName(), p.getDescription(), p.getPrice(), p.getCategoryId(), p.getBrandId(),
				p.getMaterial(), list(p.getColors()), list(p.getTags()), p.getImageUrl());
	}

	private static PolicyDoc toPolicyDoc(PolicyDocEntity d) {
		return new PolicyDoc(d.getId(), d.getTitle(), d.getDocType(), d.getValidFrom(), d.getSource());
	}

	private static List<String> list(String[] values) {
		return (values != null) ? Arrays.asList(values) : List.of();
	}

	private static boolean hasText(String s) {
		return s != null && !s.isBlank();
	}

	static String escapeLike(String raw) {
		return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_");
	}

}
