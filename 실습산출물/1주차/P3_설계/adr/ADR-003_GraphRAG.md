# ADR-003 Graph RAG = Neo4j

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-003 (W1-P3-01) |
| 주차·단계 | 1주차 · P3 설계 |
| 작성일 | 2026-11-14 |
| 입력(근거) | `P3_설계/W1-P3-01_아키텍처설계서.md` §2·§5, 요구 FR-04·05·06, AC-FR04-1~3, 실습 프롬프트 W1-P3-02(그래프 스키마)·W1-P4-03(`/search/graph`) |
| 상태 | 승인 |

## 맥락

프로모션 안내(S2)의 질문은 관계를 여러 단계 따라가야 답할 수 있다.

- "이 셔츠(P-1023)에 적용되는 할인?" → 프로모션은 상품에 직접 걸리기도 하고 **카테고리**에 걸리기도 한다. `(Promotion)-[:APPLIES_TO]->(Category)<-[:IN_CATEGORY]-(Product)` 를 따라가야 한다.
- "이 브랜드는 어느 매장에 있어?" → `(Brand)<-[:OF_BRAND]-(Product)<-[:STOCKS]-(Store)` 2홉을 따라간다.
- "이 셔츠랑 같이 사면 좋은 것?" → `(Product)-[:PAIRS_WITH]->(Product)` 를 따라간다.

이런 질문은 문서 조각을 찾는 Hybrid RAG(ADR-002)로는 경로를 보장할 수 없다. 답의 근거로 **어떤 관계를 거쳐 왔는지(경로)** 를 보여 줘야 한다(FR-14).

## 결정

- **Neo4j**(단일 인스턴스, 인증은 Secret)를 그래프 저장소로 쓴다. 상품 중심 그래프(W1-P3-02 프롬프트가 고정한 관계 그대로): `(Product)-[:IN_CATEGORY]->(Category)`, `(Product)-[:OF_BRAND]->(Brand)`, `(Promotion)-[:APPLIES_TO]->(Product|Category)`, `(Product)-[:PAIRS_WITH]->(Product)`, `(Store)-[:STOCKS]->(Product)`. 고유 제약·속성은 W1-P3-02.
- retrieval-service의 `POST /search/graph` 가 질문에서 상품·브랜드·카테고리 이름을 키워드로 찾는다. 그다음 **미리 정한 Cypher 템플릿**만 실행한다: product_promotions(상품→APPLIES_TO, 직접·카테고리 경유), category_promotions, product_co_purchase(PAIRS_WITH), brand_stores(Brand←OF_BRAND←Product←STOCKS←Store). LLM이 Cypher를 생성하지 않는다.
- 결과는 사실 목록(subject·relation·object)과 경로로 반환한다. 경로는 citation `kind: graph` 의 `path` 로 화면에 보인다.
- 그래프는 **파생 읽기 모델**이다. 원본은 시드·catalog 스키마이고 `/ingest/seed` 가 MERGE(멱등)로 채운다. 할인율·기간 같은 최종 수치는 catalog-service 진행 중 프로모션 API로 다시 확인한다(FR-04·05).

## 근거

1. **다중 홉 관계가 핵심:** 상품→카테고리→프로모션처럼 2~3홉 조회는 Cypher 패턴 한 줄로 표현되고, 경로를 그대로 근거로 돌려줄 수 있다.
2. **템플릿 Cypher로 안전성 확보:** LLM이 생성한 쿼리는 문법 오류·과도한 조회·주입 위험이 있다. 템플릿 4종이면 S2와 매장·함께 구매 질문을 덮고, 단위 테스트로 검증할 수 있다(W1-P4-03).
3. **원본 수치 재확인:** 그래프는 연결을 찾는 데만 쓰고, 표시할 수치는 catalog(원본)에서 읽어 그래프 동기화 지연으로 틀린 할인율을 안내하지 않는다(AC-FR06-1).
4. **학습 목표·생태계:** 실습이 Graph RAG를 Neo4j로 지정했고, 공식 Python 드라이버와 LangChain 연동이 있다.

## 기각한 대안

| 대안 | 기각 이유 |
|---|---|
| PostgreSQL 조인(catalog 스키마)만으로 처리 | 1주차 규모에서는 가능하다. 하지만 경로를 근거로 돌려주려면 조인 단계마다 경로를 직접 조립해야 하고, 관계 종류(함께 구매·매장)가 늘 때마다 SQL이 복잡해진다. Graph RAG 학습 목표에도 맞지 않는다 |
| LLM이 Cypher를 생성(Text2Cypher) | 로컬 3b/7b 모델로는 쿼리 정확도를 보장하기 어렵고 주입·과도 조회 위험이 있다. 2주차 평가 후 재검토 |
| 벡터 검색에 관계를 텍스트로 넣기 | "카테고리에 걸린 프로모션"처럼 간접 연결을 놓치고, 근거 경로를 보여 줄 수 없다 |
| 다른 그래프 DB(예: 임베디드 그래프 라이브러리) | 서비스 간 공유·영속성·Cypher 표준 측면에서 Neo4j보다 이점이 없고 실습 지정과 다르다 |

## 결과

| 구분 | 내용 |
|---|---|
| 긍정 | 프로모션 적용 여부를 경로와 함께 근거로 보여 준다. 쿼리가 템플릿이라 테스트·보안이 단순하다 |
| 부정 | 저장소가 하나 더 늘어 메모리·운영 부담이 생긴다. catalog 원본과 그래프 사이 동기화가 필요하다(1주차는 시드 재적재로 해결). 템플릿 밖 질문은 그래프로 답하지 못한다(Hybrid RAG로 넘김) |
| 후속 작업 | W1-P3-02: 노드·관계·제약(neo4j-schema.cypher). W1-P4-03: 템플릿 선택 단위 테스트, "린넨 셔츠에 적용되는 프로모션" 경로 1개 이상 확인. W1-P3-04: promo_agent가 graph → catalog 순서로 호출하도록 툴 계약 |
