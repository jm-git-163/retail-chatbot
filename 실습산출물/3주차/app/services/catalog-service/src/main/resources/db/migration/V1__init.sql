-- W1-P3-02 catalog-service 초기 스키마 (Flyway V1)
-- 소유: catalog-service. API는 읽기 전용(AC-FR18-2)이고 쓰기는 시드 적재뿐이다.
-- 권한(GRANT·DB 계정 분리)은 이 마이그레이션에서 설정하지 않는다 — 플랫폼 구성(W1-P4-01)에서 정한다. 확인 필요: 계정·권한 분리 방식.
-- 계약: P3_설계/api/catalog.yaml (Product·Promotion·Store·PolicyDoc 필드와 같은 이름)

CREATE SCHEMA IF NOT EXISTS catalog;

CREATE TABLE catalog.category (
    id          VARCHAR(20)  PRIMARY KEY CHECK (id ~ '^C-[A-Z]+$'),
    name        VARCHAR(50)  NOT NULL UNIQUE,
    group_name  VARCHAR(10)  NOT NULL CHECK (group_name IN ('의류', '리빙')),  -- 상위 묶음. "리빙 카테고리" = group_name '리빙'(침구·러그)
    parent_id   VARCHAR(20)  REFERENCES catalog.category (id),
    CONSTRAINT category_parent_not_self CHECK (parent_id <> id)
);

CREATE TABLE catalog.brand (
    id          VARCHAR(20)  PRIMARY KEY CHECK (id ~ '^B-[A-Z]+$'),
    name        VARCHAR(50)  NOT NULL UNIQUE,
    description VARCHAR(200)
);

CREATE TABLE catalog.product (
    id          VARCHAR(10)  PRIMARY KEY CHECK (id ~ '^P-[0-9]{4}$'),
    name        VARCHAR(100) NOT NULL,
    description TEXT,
    price       INTEGER      NOT NULL CHECK (price >= 0),          -- 원
    category_id VARCHAR(20)  NOT NULL REFERENCES catalog.category (id),
    brand_id    VARCHAR(20)  NOT NULL REFERENCES catalog.brand (id),
    material    VARCHAR(100),                                       -- 표시용 원문(예: '린넨 55%·면 45%')
    materials   TEXT[]       NOT NULL DEFAULT '{}',                 -- 정규화 소재 목록(예: {린넨,면}) — 소재 조건 검색은 이 컬럼
    colors      TEXT[]       NOT NULL DEFAULT '{}',
    tags        TEXT[]       NOT NULL DEFAULT '{}',
    image_url   VARCHAR(300),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX ix_product_category_price ON catalog.product (category_id, price);   -- S1 조건 검색(카테고리 + 가격 상한)
CREATE INDEX ix_product_brand          ON catalog.product (brand_id);
CREATE INDEX ix_product_tags           ON catalog.product USING GIN (tags);
CREATE INDEX ix_product_colors         ON catalog.product USING GIN (colors);
-- 소재 검색: materials @> ARRAY['린넨'] (GIN). material ILIKE '%린넨%' 는 btree를 못 쓰고,
-- pg_trgm 도 두 글자 한글 패턴에서는 뽑을 트라이그램이 없어 인덱스가 소용없다(W1-P3-02 검증 기록 실측).
CREATE INDEX ix_product_materials      ON catalog.product USING GIN (materials);

-- 함께 구매 추천(그래프 PAIRS_WITH 의 원본)
CREATE TABLE catalog.product_pair (
    product_id        VARCHAR(10) NOT NULL REFERENCES catalog.product (id) ON DELETE CASCADE,
    paired_product_id VARCHAR(10) NOT NULL REFERENCES catalog.product (id) ON DELETE CASCADE,
    PRIMARY KEY (product_id, paired_product_id),
    CHECK (product_id <> paired_product_id)
);

CREATE TABLE catalog.promotion (
    id             VARCHAR(20)  PRIMARY KEY CHECK (id ~ '^PR-[0-9]{4}-[0-9A-Z]+$'),
    name           VARCHAR(100) NOT NULL,
    discount_type  VARCHAR(10)  NOT NULL CHECK (discount_type IN ('percent', 'amount')),
    discount_value INTEGER      NOT NULL CHECK (discount_value > 0),
    starts_on      DATE         NOT NULL,                             -- 시작일 00:00 KST부터
    ends_on        DATE         NOT NULL,                             -- 종료일 23:59:59 KST까지(AC-FR05-1)
    channel        VARCHAR(10)  NOT NULL CHECK (channel IN ('online', 'store', 'all')),
    stackable      BOOLEAN      NOT NULL DEFAULT FALSE,
    conditions     VARCHAR(300),
    CHECK (ends_on >= starts_on),
    CHECK (discount_type <> 'percent' OR discount_value <= 90)
);
CREATE INDEX ix_promotion_period ON catalog.promotion (starts_on, ends_on);
-- channel(값 3종)은 인덱스를 두지 않는다: 기간 조건으로 먼저 좁힌 뒤 거르는 저카디널리티 컬럼.
-- 진행 중 판정식(D-5, DB 시간대와 무관하게 KST 날짜로 비교):
--   starts_on <= (:at AT TIME ZONE 'Asia/Seoul')::date AND ends_on >= (:at AT TIME ZONE 'Asia/Seoul')::date   (:at = timestamptz)

-- 프로모션 적용 대상: 상품 또는 카테고리 중 정확히 하나(그래프 APPLIES_TO 의 원본)
CREATE TABLE catalog.promotion_product (
    id           BIGSERIAL   PRIMARY KEY,
    promotion_id VARCHAR(20) NOT NULL REFERENCES catalog.promotion (id) ON DELETE CASCADE,
    product_id   VARCHAR(10) REFERENCES catalog.product (id) ON DELETE CASCADE,
    category_id  VARCHAR(20) REFERENCES catalog.category (id) ON DELETE CASCADE,
    CHECK ((product_id IS NOT NULL)::int + (category_id IS NOT NULL)::int = 1)
);
CREATE UNIQUE INDEX ux_promotion_product  ON catalog.promotion_product (promotion_id, product_id)  WHERE product_id IS NOT NULL;
CREATE UNIQUE INDEX ux_promotion_category ON catalog.promotion_product (promotion_id, category_id) WHERE category_id IS NOT NULL;
CREATE INDEX ix_promotion_product_product  ON catalog.promotion_product (product_id);
CREATE INDEX ix_promotion_product_category ON catalog.promotion_product (category_id);

CREATE TABLE catalog.store (
    id      VARCHAR(20)  PRIMARY KEY CHECK (id ~ '^S-[A-Z]+$'),
    name    VARCHAR(100) NOT NULL UNIQUE,
    region  VARCHAR(50)  NOT NULL
);

-- 매장 취급 상품(그래프 STOCKS 의 원본, GET /api/catalog/stores?productId=). 재고 수량이 아니라 "취급 여부"다.
CREATE TABLE catalog.store_product (
    store_id   VARCHAR(20) NOT NULL REFERENCES catalog.store (id) ON DELETE CASCADE,
    product_id VARCHAR(10) NOT NULL REFERENCES catalog.product (id) ON DELETE CASCADE,
    PRIMARY KEY (store_id, product_id)
);
CREATE INDEX ix_store_product_product ON catalog.store_product (product_id);

-- 정책 문서·브랜드 가이드 메타(본문 검색은 retrieval-service의 kb 인덱스)
CREATE TABLE catalog.policy_doc (
    id          VARCHAR(30)  PRIMARY KEY CHECK (id ~ '^(POL|BG)-[A-Z-]+$'),
    title       VARCHAR(200) NOT NULL,
    doc_type    VARCHAR(20)  NOT NULL CHECK (doc_type IN ('policy', 'brand_guide')),
    valid_from  DATE         NOT NULL,
    source      VARCHAR(200) NOT NULL,
    clause_count INTEGER     NOT NULL DEFAULT 0 CHECK (clause_count >= 0),
    tags        TEXT[]       NOT NULL DEFAULT '{}'
);
-- doc_type(값 2종, 9행)은 인덱스를 두지 않는다.
