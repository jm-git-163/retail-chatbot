// W1-P3-02 Neo4j 그래프 스키마(DDL) — 상품 중심 관계 그래프(파생 읽기 모델, 원본: catalog 스키마·시드)
// 이 파일은 제약·인덱스만 담는다. 적용: cypher-shell -f neo4j-schema.cypher (W1-P4-01 apply-schemas).
// IF NOT EXISTS 라 여러 번 실행해도 된다. 문법은 Neo4j Cypher Manual(managing constraints·indexes) 기준.
// 관계 MERGE(적재)와 조회 템플릿은 neo4j-queries.cypher 에 실제 실행 문장으로 둔다(파라미터가 있어 -f 로 일괄 실행하지 않는다).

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
