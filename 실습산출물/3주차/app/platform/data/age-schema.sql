-- W3-P4-02 PostgreSQL + Apache AGE 그래프 스키마 — neo4j-schema.cypher(제약 5·이름 인덱스 3)에 대응하는 SQL.
-- 전제: 확장 AGE 가 설치돼 있음(Azure: 서버 매개변수 azure.extensions·shared_preload_libraries 에 AGE → 재시작 →
--       관리자가 한 번 CREATE EXTENSION IF NOT EXISTS age CASCADE; 앱 계정은 확장을 만들지 않는다).
-- {graph} 는 실행기(stores_age.load_age_ddl)가 AGE_GRAPH 값(식별자 검사 후)으로 바꾼다. 모든 문장은 여러 번 실행해도 된다.
-- 문장 구분자는 세미콜론(문장 안에 세미콜론을 쓰지 않는다).

SELECT ag_catalog.create_graph('{graph}')
WHERE NOT EXISTS (SELECT 1 FROM ag_catalog.ag_graph WHERE name = '{graph}');

-- 레이블(테이블)을 미리 만든다 — 인덱스를 걸 테이블이 있어야 하므로
SELECT ag_catalog.create_vlabel('{graph}'::cstring, l::cstring) FROM unnest(ARRAY['Product','Category','Brand','Promotion','Store']) AS l
WHERE NOT EXISTS (SELECT 1 FROM ag_catalog.ag_label a JOIN ag_catalog.ag_graph g ON a.graph = g.graphid
                  WHERE g.name = '{graph}' AND a.name = l);

SELECT ag_catalog.create_elabel('{graph}'::cstring, l::cstring) FROM unnest(ARRAY['IN_CATEGORY','OF_BRAND','APPLIES_TO','PAIRS_WITH','STOCKS']) AS l
WHERE NOT EXISTS (SELECT 1 FROM ag_catalog.ag_label a JOIN ag_catalog.ag_graph g ON a.graph = g.graphid
                  WHERE g.name = '{graph}' AND a.name = l);

-- 제약 대응: id 유일(Neo4j REQUIRE n.id IS UNIQUE). 속성 접근 함수 = AGE 가 n.id 를 바꾸는 식과 같은 형태
CREATE UNIQUE INDEX IF NOT EXISTS product_id_unique ON "{graph}"."Product" (ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, '"id"'::ag_catalog.agtype]));
CREATE UNIQUE INDEX IF NOT EXISTS category_id_unique ON "{graph}"."Category" (ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, '"id"'::ag_catalog.agtype]));
CREATE UNIQUE INDEX IF NOT EXISTS brand_id_unique ON "{graph}"."Brand" (ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, '"id"'::ag_catalog.agtype]));
CREATE UNIQUE INDEX IF NOT EXISTS promotion_id_unique ON "{graph}"."Promotion" (ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, '"id"'::ag_catalog.agtype]));
CREATE UNIQUE INDEX IF NOT EXISTS store_id_unique ON "{graph}"."Store" (ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, '"id"'::ag_catalog.agtype]));

-- 조회 인덱스: MATCH (n:L {id: $x}) 는 properties @> {…} 포함 검사로 바뀌므로 GIN 이 쓰인다
CREATE INDEX IF NOT EXISTS product_props_gin ON "{graph}"."Product" USING gin (properties);
CREATE INDEX IF NOT EXISTS category_props_gin ON "{graph}"."Category" USING gin (properties);
CREATE INDEX IF NOT EXISTS brand_props_gin ON "{graph}"."Brand" USING gin (properties);
CREATE INDEX IF NOT EXISTS promotion_props_gin ON "{graph}"."Promotion" USING gin (properties);
CREATE INDEX IF NOT EXISTS store_props_gin ON "{graph}"."Store" USING gin (properties)
