package com.moa.retail.catalog.domain;

import java.util.Collection;
import java.util.List;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

/** catalog 스키마 Spring Data 저장소(읽기 전용으로만 쓴다). */
public final class CatalogRepositories {

	private CatalogRepositories() {
	}

	public interface CategoryRepository extends JpaRepository<CategoryEntity, String> {

	}

	public interface ProductRepository extends JpaRepository<ProductEntity, String> {

	}

	public interface PromotionRepository extends JpaRepository<PromotionEntity, String> {

	}

	public interface PromotionTargetRepository extends JpaRepository<PromotionTargetEntity, Long> {

		List<PromotionTargetEntity> findByPromotionIdIn(Collection<String> promotionIds);

	}

	public interface StoreRepository extends JpaRepository<StoreEntity, String> {

		@Query(value = "select s from StoreEntity s where :productId member of s.productIds",
				countQuery = "select count(s) from StoreEntity s where :productId member of s.productIds")
		Page<StoreEntity> findByProductId(@Param("productId") String productId, Pageable pageable);

	}

	public interface PolicyDocRepository extends JpaRepository<PolicyDocEntity, String> {

		Page<PolicyDocEntity> findByDocType(String docType, Pageable pageable);

	}

}
