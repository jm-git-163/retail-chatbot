-- W3-P6-01 PostgreSQL Flexible Server 첫 설정 — Entra 관리자(배포한 사람)가 실행한다(deploy-azure.ps1 6단계). 여러 번 실행해도 된다.
-- 비밀번호 계정은 없다(passwordAuth Disabled). 앱은 워크로드 ID 토큰으로 로그인하고, DB 역할 이름 = 관리 ID 이름.
-- psql 변수(-v): retrieval_name/oid, ingest_name/oid, chat_name/oid, catalog_name/oid (Bicep 출력 identities)
-- 함수: pgaadauth_create_principal_with_oid(역할명, 개체ID, 'service', isAdmin, isMfa) — learn.microsoft.com/azure/postgresql/security/security-manage-entra-users
--
-- 권한 원칙(R1 차단 4 반영): Azure 관리자는 superuser 가 아니다. 그래서 관리자는 "자기 것"에만 손댄다.
--   ① 역할 만들기 ② retail 데이터베이스 만들기(관리자 소유) ③ AGE 확장(관리자 소유) ④ 자기 소유 객체에 대한 GRANT.
--   스키마는 각 서비스가 직접 만든다(catalog·chat = Flyway, 그래프 = 색인 Job). 그래프 읽기 권한도 소유자(색인 Job)가 준다
--   (stores_age.load_age_ddl 의 reader GRANT). 관리자가 남의 스키마 소유권을 바꾸는 문장은 없다.

\set ON_ERROR_STOP on
\c postgres
SELECT pgaadauth_create_principal_with_oid(:'retrieval_name', :'retrieval_oid', 'service', false, false)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'retrieval_name');
SELECT pgaadauth_create_principal_with_oid(:'ingest_name', :'ingest_oid', 'service', false, false)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'ingest_name');
SELECT pgaadauth_create_principal_with_oid(:'chat_name', :'chat_oid', 'service', false, false)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'chat_name');
SELECT pgaadauth_create_principal_with_oid(:'catalog_name', :'catalog_oid', 'service', false, false)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'catalog_name');
-- 데이터베이스는 Bicep 이 아니라 여기서 만든다 → 소유자 = 이 관리자(그래서 아래 GRANT 를 줄 수 있다)
SELECT 'CREATE DATABASE retail ENCODING ''UTF8'' TEMPLATE template0'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'retail') \gexec

\c retail
-- shared_preload_libraries=age 반영(서버 재시작) 뒤여야 한다. Azure 에서는 LOAD 'age' 를 하지 않는다
CREATE EXTENSION IF NOT EXISTS age CASCADE;

-- >>> AGE-GRANTS (tests/test_age.py 가 이 구간을 그대로 읽어 비superuser 로 실행해 본다 — 고치면 시험도 같이 돈다)
-- 스키마를 만들 수 있는 권한: catalog·chat(Flyway 가 자기 스키마 생성) + ingest(create_graph 가 그래프 스키마 생성)
GRANT CREATE ON DATABASE retail TO :"catalog_name", :"chat_name", :"ingest_name";
-- AGE 카탈로그: 둘 다 읽기(cypher() 가 그래프·레이블 목록을 읽음), 그래프를 만드는 ingest 만 쓰기
GRANT USAGE ON SCHEMA ag_catalog TO :"retrieval_name", :"ingest_name";
GRANT SELECT ON ag_catalog.ag_graph, ag_catalog.ag_label TO :"retrieval_name";
GRANT SELECT, INSERT, UPDATE, DELETE ON ag_catalog.ag_graph, ag_catalog.ag_label TO :"ingest_name";
-- <<< AGE-GRANTS
