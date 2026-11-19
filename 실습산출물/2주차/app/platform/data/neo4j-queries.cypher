// W1-P3-02 Neo4j 적재(MERGE)·조회 템플릿 — retrieval-service 가 파라미터와 함께 한 문장씩 실행한다.
// 형식: "// @name <이름>" 줄 다음부터 ";" 까지가 한 문장이다. 파라미터는 $이름.
// 관계(W1-P3-02 프롬프트 고정): IN_CATEGORY·OF_BRAND·APPLIES_TO·PAIRS_WITH·STOCKS
// STOCKS = 매장 "취급" 상품(재고 수량 아님. 원본 catalog.store_product)
// 날짜 판정(D-5): $at 은 오프셋이 있는 ISO-8601 date-time 문자열. KST 날짜로 바꾼 뒤 starts_on <= 날짜 <= ends_on.
//   date(datetime({datetime: datetime($at), timezone: 'Asia/Seoul'}))  — Cypher Manual temporal functions 기준, 실측은 W1-P3-02 검증 기록

// ── 적재(멱등). $rows = 시드 배열(행 구조는 각 문장 주석) ─────────────────────────────

// @name ingest_categories
// $rows: [{id, name, group_name}]
UNWIND $rows AS r
MERGE (c:Category {id: r.id})
SET c.name = r.name, c.group_name = r.group_name;

// @name ingest_brands
// $rows: [{id, name}]
UNWIND $rows AS r
MERGE (b:Brand {id: r.id})
SET b.name = r.name;

// @name ingest_products
// $rows: [{id, name, price, material, tags, category_id, brand_id}]
UNWIND $rows AS r
MERGE (p:Product {id: r.id})
SET p.name = r.name, p.price = r.price, p.material = r.material, p.tags = r.tags
WITH p, r
MATCH (c:Category {id: r.category_id})
MATCH (b:Brand {id: r.brand_id})
MERGE (p)-[:IN_CATEGORY]->(c)
MERGE (p)-[:OF_BRAND]->(b);

// @name ingest_pairs
// $rows: [{product_id, paired_product_id}]
UNWIND $rows AS r
MATCH (a:Product {id: r.product_id})
MATCH (b:Product {id: r.paired_product_id})
MERGE (a)-[:PAIRS_WITH]->(b);

// @name ingest_promotions
// $rows: [{id, name, discount_type, discount_value, starts_on, ends_on, channel, stackable}] (날짜는 'yyyy-MM-dd')
UNWIND $rows AS r
MERGE (pr:Promotion {id: r.id})
SET pr.name = r.name, pr.discount_type = r.discount_type, pr.discount_value = r.discount_value,
    pr.starts_on = date(r.starts_on), pr.ends_on = date(r.ends_on),
    pr.channel = r.channel, pr.stackable = r.stackable;

// @name ingest_promotion_targets
// $rows: [{promotion_id, product_id, category_id}] — product_id·category_id 중 정확히 하나(catalog.promotion_product 와 같은 규칙)
UNWIND $rows AS r
MATCH (pr:Promotion {id: r.promotion_id})
OPTIONAL MATCH (p:Product {id: r.product_id})
OPTIONAL MATCH (c:Category {id: r.category_id})
WITH pr, coalesce(p, c) AS t
WHERE t IS NOT NULL
MERGE (pr)-[:APPLIES_TO]->(t);

// @name ingest_stores
// $rows: [{id, name, region, product_ids}]
UNWIND $rows AS r
MERGE (s:Store {id: r.id})
SET s.name = r.name, s.region = r.region
WITH s, r
UNWIND r.product_ids AS pid
MATCH (p:Product {id: pid})
MERGE (s)-[:STOCKS]->(p);

// ── 조회 템플릿(GraphResponse.template 값과 같은 이름) ─────────────────────────────

// @name product_promotions
// S2 "이 상품에 적용되는 할인" — 직접 연결 + 카테고리 경유를 UNION 으로 모아 프로모션당 1행(중복 0).
// 진행 중·종료·시작 전을 모두 돌려주고 status 로 구분한다(AC-FR05-2: 종료도 안내해야 하므로 걸러내지 않는다).
// $pid: 상품 ID, $at: ISO-8601 date-time(오프셋 포함)
MATCH (p:Product {id: $pid})
CALL (p) {
  MATCH (pr:Promotion)-[:APPLIES_TO]->(p)
  RETURN pr, ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Product ' + p.id + ')'] AS path
  UNION
  MATCH (pr:Promotion)-[:APPLIES_TO]->(c:Category)<-[:IN_CATEGORY]-(p)
  RETURN pr, ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Category ' + c.name + ')', '<-[:IN_CATEGORY]-', '(Product ' + p.id + ')'] AS path
}
WITH p, pr, collect(path) AS paths, date(datetime({datetime: datetime($at), timezone: 'Asia/Seoul'})) AS today
RETURN p.id AS subject, 'APPLIES_TO' AS relation, pr.id AS object, paths,
       CASE WHEN today < pr.starts_on THEN 'upcoming' WHEN today > pr.ends_on THEN 'ended' ELSE 'active' END AS status,
       pr.starts_on AS starts_on, pr.ends_on AS ends_on, pr.channel AS channel, pr.stackable AS stackable
ORDER BY status, object;

// @name category_promotions
// "이 카테고리에 적용되는 할인" — 카테고리 직접 + 그 카테고리 상품 직접 대상(상품 단위 행사)을 status 와 함께
// $cid: 카테고리 ID, $at: ISO-8601 date-time
MATCH (c:Category {id: $cid})
CALL (c) {
  MATCH (pr:Promotion)-[:APPLIES_TO]->(c)
  RETURN pr, 'category' AS scope, ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Category ' + c.name + ')'] AS path
  UNION
  MATCH (pr:Promotion)-[:APPLIES_TO]->(p:Product)-[:IN_CATEGORY]->(c)
  RETURN pr, 'product' AS scope, ['(Promotion ' + pr.id + ')', '-[:APPLIES_TO]->', '(Product ' + p.id + ')', '-[:IN_CATEGORY]->', '(Category ' + c.name + ')'] AS path
}
WITH c, pr, collect(DISTINCT scope) AS scopes, collect(path) AS paths, date(datetime({datetime: datetime($at), timezone: 'Asia/Seoul'})) AS today
RETURN c.id AS subject, 'APPLIES_TO' AS relation, pr.id AS object, scopes, paths,
       CASE WHEN today < pr.starts_on THEN 'upcoming' WHEN today > pr.ends_on THEN 'ended' ELSE 'active' END AS status,
       pr.starts_on AS starts_on, pr.ends_on AS ends_on, pr.channel AS channel, pr.stackable AS stackable
ORDER BY status, object;

// @name product_co_purchase
// "같이 사면 좋은 상품" — PAIRS_WITH 는 A→B 한 방향으로 저장하므로 양방향으로 읽는다
// $pid: 상품 ID
MATCH (p:Product {id: $pid})-[:PAIRS_WITH]-(q:Product)
RETURN DISTINCT p.id AS subject, 'PAIRS_WITH' AS relation, q.id AS object, q.name AS name, q.price AS price,
       ['(Product ' + p.id + ')', '-[:PAIRS_WITH]-', '(Product ' + q.id + ')'] AS path
ORDER BY object;

// @name brand_stores
// "이 브랜드 상품은 어느 매장에?" — (Brand)<-OF_BRAND-(Product)<-STOCKS-(Store) 2홉, 매장당 1행
// $bid: 브랜드 ID
MATCH (b:Brand {id: $bid})<-[:OF_BRAND]-(p:Product)<-[:STOCKS]-(s:Store)
WITH b, s, collect(p.id) AS product_ids
RETURN b.id AS subject, 'STOCKS' AS relation, s.id AS object, s.name AS name, product_ids,
       ['(Brand ' + b.id + ')', '<-[:OF_BRAND]-', '(Product)', '<-[:STOCKS]-', '(Store ' + s.id + ')'] AS path
ORDER BY object;
