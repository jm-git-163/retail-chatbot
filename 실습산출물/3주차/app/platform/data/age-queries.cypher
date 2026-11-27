// W3-P4-02 PostgreSQL + Apache AGE 판 적재·조회 문장 — neo4j-queries.cypher 와 같은 @name, 같은 결과 열.
// 형식은 neo4j-queries.cypher 와 같다("// @name <이름>" 다음 줄부터 ";" 까지). 실행기: retrieval_service/stores_age.py
// AGE(openCypher 부분집합)에 맞춰 바꾼 곳(근거: age-manual, W3-P3-01 설계서 §5.2 호환 표):
//   ① CALL (x) { … UNION … } 서브쿼리 없음 → MATCH 한 번 + id() 비교 + CASE 로 경로 구분
//   ② date()/datetime() 없음 → starts_on·ends_on 은 'yyyy-MM-dd' 문자열, 오늘 날짜 $today(KST)는 앱이 계산해 넘김
//   ③ 레이블 조건 (t:Product) 대신 label(t) = 'Product'
//   ④ RETURN 항목은 모두 "AS 별칭"(SQL 열 정의 AS (… agtype) 를 별칭에서 만든다)
// 제약(UNIQUE)·인덱스는 Cypher DDL 이 없어 age-schema.sql(SQL)로 만든다.

// ── 적재(멱등) ────────────────────────────────────────────────────────────────

// @name ingest_categories
UNWIND $rows AS r
MERGE (c:Category {id: r.id})
SET c.name = r.name, c.group_name = r.group_name;

// @name ingest_brands
UNWIND $rows AS r
MERGE (b:Brand {id: r.id})
SET b.name = r.name;

// @name ingest_products
UNWIND $rows AS r
MERGE (p:Product {id: r.id})
SET p.name = r.name, p.price = r.price, p.material = r.material, p.tags = r.tags
WITH p, r
MATCH (c:Category {id: r.category_id})
MATCH (b:Brand {id: r.brand_id})
MERGE (p)-[:IN_CATEGORY]->(c)
MERGE (p)-[:OF_BRAND]->(b);

// @name ingest_pairs
UNWIND $rows AS r
MATCH (a:Product {id: r.product_id})
MATCH (b:Product {id: r.paired_product_id})
MERGE (a)-[:PAIRS_WITH]->(b);

// @name ingest_promotions
// 날짜는 문자열 그대로('yyyy-MM-dd') — 사전순 비교 = 날짜 비교
UNWIND $rows AS r
MERGE (pr:Promotion {id: r.id})
SET pr.name = r.name, pr.discount_type = r.discount_type, pr.discount_value = r.discount_value,
    pr.starts_on = r.starts_on, pr.ends_on = r.ends_on,
    pr.channel = r.channel, pr.stackable = r.stackable;

// @name ingest_promotion_targets
// product_id·category_id 중 정확히 하나. OPTIONAL MATCH + coalesce 대신 레이블·id 조건으로 대상 1개를 찾는다
UNWIND $rows AS r
MATCH (pr:Promotion {id: r.promotion_id})
MATCH (t)
WHERE (label(t) = 'Product' AND t.id = r.product_id) OR (label(t) = 'Category' AND t.id = r.category_id)
MERGE (pr)-[:APPLIES_TO]->(t);

// @name ingest_stores
UNWIND $rows AS r
MERGE (s:Store {id: r.id})
SET s.name = r.name, s.region = r.region
WITH s, r
UNWIND r.product_ids AS pid
MATCH (p:Product {id: pid})
MERGE (s)-[:STOCKS]->(p);

// ── 조회 템플릿 ───────────────────────────────────────────────────────────────

// @name product_promotions
// 직접 대상 + 카테고리 경유를 한 MATCH 로. 상품은 카테고리가 반드시 있다(catalog.product.category_id NOT NULL).
// paths 순서 = 직접 경로 먼저: collect(직접) + collect(경유) 로 이어 붙여 순서를 '구조로' 고정한다
// (ORDER BY 뒤 collect 순서는 PostgreSQL 이 보장하지 않음 — R1). collect 는 null 을 버린다. $pid, $today('yyyy-MM-dd', KST)
MATCH (p:Product {id: $pid})-[:IN_CATEGORY]->(c:Category)
MATCH (pr:Promotion)-[:APPLIES_TO]->(t)
WHERE id(t) = id(p) OR id(t) = id(c)
WITH p, pr,
     CASE WHEN id(t) = id(p) THEN ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Product ' + p.id + ')'] END AS direct,
     CASE WHEN id(t) <> id(p) THEN ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Category ' + c.name + ')', '<-[:IN_CATEGORY]-', '(Product ' + p.id + ')'] END AS via
WITH p, pr, collect(direct) + collect(via) AS paths
RETURN p.id AS subject, 'APPLIES_TO' AS relation, pr.id AS object, paths AS paths,
       CASE WHEN $today < pr.starts_on THEN 'upcoming' WHEN $today > pr.ends_on THEN 'ended' ELSE 'active' END AS status,
       pr.starts_on AS starts_on, pr.ends_on AS ends_on, pr.channel AS channel, pr.stackable AS stackable
ORDER BY status, object;

// @name category_promotions
// 카테고리 직접(scope category) + 그 카테고리 상품 직접(scope product). $cid, $today
MATCH (c:Category {id: $cid})
MATCH (pr:Promotion)-[:APPLIES_TO]->(t)
OPTIONAL MATCH (t)-[:IN_CATEGORY]->(tc:Category)
WITH c, pr, t, tc
WHERE id(t) = id(c) OR (tc IS NOT NULL AND id(tc) = id(c))
WITH c, pr, CASE WHEN id(t) = id(c) THEN 'category' ELSE 'product' END AS scope,
     CASE WHEN id(t) = id(c) THEN ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Category ' + c.name + ')'] END AS cpath,
     CASE WHEN id(t) <> id(c) THEN ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Product ' + t.id + ')', '-[:IN_CATEGORY]->', '(Category ' + c.name + ')'] END AS ppath
WITH c, pr, collect(DISTINCT scope) AS scopes, collect(cpath) + collect(ppath) AS paths
RETURN c.id AS subject, 'APPLIES_TO' AS relation, pr.id AS object, scopes AS scopes, paths AS paths,
       CASE WHEN $today < pr.starts_on THEN 'upcoming' WHEN $today > pr.ends_on THEN 'ended' ELSE 'active' END AS status,
       pr.starts_on AS starts_on, pr.ends_on AS ends_on, pr.channel AS channel, pr.stackable AS stackable
ORDER BY status, object;

// @name product_co_purchase
// $pid
MATCH (p:Product {id: $pid})-[:PAIRS_WITH]-(q:Product)
RETURN DISTINCT p.id AS subject, 'PAIRS_WITH' AS relation, q.id AS object, q.name AS name, q.price AS price,
       ['(Product ' + p.id + ')', '-[:PAIRS_WITH]-', '(Product ' + q.id + ')'] AS path
ORDER BY object;

// @name brand_stores
// $bid
MATCH (b:Brand {id: $bid})<-[:OF_BRAND]-(p:Product)<-[:STOCKS]-(s:Store)
WITH b, s, collect(p.id) AS product_ids
RETURN b.id AS subject, 'STOCKS' AS relation, s.id AS object, s.name AS name, product_ids AS product_ids,
       ['(Brand ' + b.id + ')', '<-[:OF_BRAND]-', '(Product)', '<-[:STOCKS]-', '(Store ' + s.id + ')'] AS path
ORDER BY object;
