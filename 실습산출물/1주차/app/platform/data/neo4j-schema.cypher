// W1-P3-02 Neo4j 그래프 스키마 — 상품 중심 관계 그래프(파생 읽기 모델, 원본: catalog 스키마·시드)
// 관계(W1-P3-02 프롬프트 고정):
//   (Product)-[:IN_CATEGORY]->(Category)
//   (Product)-[:OF_BRAND]->(Brand)
//   (Promotion)-[:APPLIES_TO]->(Product|Category)
//   (Product)-[:PAIRS_WITH]->(Product)
//   (Store)-[:STOCKS]->(Product)
// 고유 제약: 노드 속성 uniqueness 제약(Community Edition 사용 가능). 문법은 Neo4j Cypher Manual(managing constraints) 기준.
// 적용: cypher-shell -f neo4j-schema.cypher (W1-P4-01 apply-schemas). IF NOT EXISTS 라 여러 번 실행해도 된다.

CREATE CONSTRAINT product_id_unique IF NOT EXISTS
FOR (n:Product) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT category_id_unique IF NOT EXISTS
FOR (n:Category) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT brand_id_unique IF NOT EXISTS
FOR (n:Brand) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT promotion_id_unique IF NOT EXISTS
FOR (n:Promotion) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT store_id_unique IF NOT EXISTS
FOR (n:Store) REQUIRE n.id IS UNIQUE;

// 이름 매칭(/search/graph 의 키워드 → 노드)용 조회 인덱스
CREATE INDEX product_name IF NOT EXISTS FOR (n:Product) ON (n.name);
CREATE INDEX category_name IF NOT EXISTS FOR (n:Category) ON (n.name);
CREATE INDEX brand_name IF NOT EXISTS FOR (n:Brand) ON (n.name);

// 노드 속성(시드 → MERGE, retrieval-service /ingest/seed):
//   Product  {id, name, price, material, tags}
//   Category {id, name}
//   Brand    {id, name}
//   Promotion{id, name, discount_type, discount_value, starts_on: date, ends_on: date, channel, stackable}
//   Store    {id, name, region}
//
// MERGE 예(멱등, 실제 적재는 retrieval-service 코드가 파라미터로 실행):
//   MERGE (p:Product {id: $id}) SET p.name = $name, p.price = $price
//   MERGE (c:Category {id: $category_id}) MERGE (p)-[:IN_CATEGORY]->(c)
//   MERGE (pr:Promotion {id: $promo_id}) SET pr.starts_on = date($starts_on), pr.ends_on = date($ends_on)
//   MATCH (pr:Promotion {id: $promo_id}), (t {id: $target_id}) WHERE t:Product OR t:Category MERGE (pr)-[:APPLIES_TO]->(t)
//
// S2 다중 홉 조회 템플릿 예(product_promotions — 직접 + 카테고리 경유, at = 질의 날짜 KST):
//   MATCH (p:Product {id: $pid})
//   OPTIONAL MATCH path1 = (pr1:Promotion)-[:APPLIES_TO]->(p)
//   OPTIONAL MATCH path2 = (pr2:Promotion)-[:APPLIES_TO]->(:Category)<-[:IN_CATEGORY]-(p)
//   WITH [x IN collect(path1) + collect(path2) WHERE x IS NOT NULL] AS paths
//   UNWIND paths AS path
//   WITH path, head(nodes(path)) AS pr
//   WHERE pr.starts_on <= date($at) <= pr.ends_on
//   RETURN pr.id, [n IN nodes(path) | coalesce(n.id, n.name)] AS path
