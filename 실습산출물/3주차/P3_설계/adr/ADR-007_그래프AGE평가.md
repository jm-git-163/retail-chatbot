# ADR-007 그래프 = PostgreSQL + Apache AGE, 폴백 = SQL

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-007 (W3-P3-01) |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 |
| 입력(근거) | `W3-P3-01` §5, 1주차 ADR-003(Graph RAG = Neo4j), `platform/data/neo4j-queries.cypher`, Apache AGE 매뉴얼, Azure AGE 문서 |
| 상태 | 검증(qc-chief R4 까지 반영 — 클라우드 실측 전) |

## 맥락
그래프 RAG(ADR-003)는 고정 템플릿 4종(상품·카테고리 프로모션, 함께 구매, 브랜드 매장)과 적재 문장 7개를 Neo4j community 에서 돌린다. Azure 에서 Neo4j 를 계속 쓰려면 StatefulSet 직접 운영 또는 별도 업체(AuraDB)가 필요하다.

## 결정
- catalog·chat 과 **같은 PostgreSQL Flexible Server** 에 AGE 확장을 켜고 그래프 `retail_graph` 를 둔다.
- 템플릿은 AGE 가 지원하는 openCypher 로 다시 쓴다(`age-queries.cypher`): `CALL{}` 서브쿼리(AGE 1.7.0 구문 오류) → 단일 MATCH + CASE + collect 이어 붙이기, 날짜 함수 → 'yyyy-MM-dd' 문자열 비교 + 앱이 계산한 `$today`, 제약 → SQL 고유 인덱스.
- `GraphStore.run` 프로토콜을 지키는 실행기(`stores_age.py`)로 감싸 서비스 로직은 바꾸지 않는다.
- **채택 조건**(평가 기준 G1~G3): 시드 정답과 4템플릿 결과 100% 일치(3개 기준일), MERGE 멱등, 템플릿 p95 < 4초(목표 100ms). 실패하면 같은 자리에 SQL 판(색인 Job 이 그래프 스키마 안에 만드는 관계 표 + 조인)을 둔다 — catalog 스키마는 직접 읽지 않는다(서비스별 데이터 소유).

## 근거
1. 추가 서버·비용 0, Entra·백업·VNet 을 catalog 와 공유.
2. openCypher 를 유지해 "경로를 근거로 보여 주는" 그래프 RAG 의 의도(ADR-003)를 지킨다.
3. 바뀌는 부분이 문장 파일 1개 + 실행기 1개로 격리된다.

## 기각한 대안
| 대안 | 기각 이유 |
|---|---|
| Neo4j AuraDB | 별도 업체·과금, 워크로드 ID 미지원(비밀번호 남음) |
| Neo4j StatefulSet(AKS) | 관리형 원칙 위배, 비밀번호 |
| Cosmos DB Gremlin | 쿼리 언어 전면 재작성 |

## 결과
- 감수: AGE 는 Cypher 부분집합이라 새 템플릿을 쓸 때 제약(서브쿼리·시간 함수 없음, RETURN 별칭 필수)을 지켜야 한다 — `test_age.py` 가 검사.
- 실측(로컬, RUN_TS 2611271820): AGE 시험 16/16(단위 10 + 실DB 5 + 비superuser 1), 템플릿 p95: product_promotions 1.36ms · category_promotions 2.10ms · product_co_purchase 7.51ms · brand_stores 1.39ms(최대 307ms = 첫 호출 계획 수립). 실측에서 찾은 결함 1건(`create_vlabel` 인자형 cstring) 수정.
- 미확정: 비관리자 계정의 `create_graph` 권한(Azure), Azure 환경 지연.
