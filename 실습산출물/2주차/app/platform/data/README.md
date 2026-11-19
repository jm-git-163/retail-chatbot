# app/platform/data — 검색 인덱스·그래프 정의

| 항목 | 내용 |
|---|---|
| 문서 ID | W1-P3-02 (부속) |
| 주차·단계 | 1주차 · P3 설계 |
| 작성일 | 2026-11-14 (개정 1: qc-chief 반려 F12 — JSON 안의 `_comment` 설명을 이 파일로 옮김) |
| 입력(근거) | `P3_설계/W1-P3-02_데이터설계서.md` §3·§4, 공식 문서(설계서 §7) |
| 상태 | 검증 |

JSON 파일에는 설명 키를 두지 않는다. ES는 정의 밖 최상위 키가 있으면 `unknown key [_comment] for create index`(HTTP 400)로 거부하므로, 파일을 **수정 없이 그대로** 요청 본문으로 보낼 수 있어야 한다(W1-P3-02 검증 기록에서 실측).

| 파일 | 대상 | 적용 방법(W1-P4-01 apply-schemas) | 실측 |
|---|---|---|---|
| `es-index-kb.json` | Elasticsearch 인덱스 `kb-v1`(별칭 `kb`) | `PUT /kb-v1` ← 파일 전체(그대로). nori 플러그인 필요(`analysis-nori`) | `app/tools/test_search_index.py` |
| `qdrant-kb.json` | Qdrant 컬렉션 `kb_v1`(별칭 `kb`) | **요청 본문이 아니라 적용 목록**이다: ① `PUT /collections/{collection_name}` ← `collection` ② `PUT /collections/{collection_name}/index` ← `payload_indexes` 각 항목 ③ `POST /collections/aliases` ← `alias`. `point_payload_example` 은 적재 payload 모양(ES 필드 이름과 같음) | `app/tools/test_search_index.py` |
| `neo4j-schema.cypher` | Neo4j 제약 5·인덱스 3(DDL) | `cypher-shell -f neo4j-schema.cypher`. `IF NOT EXISTS` 라 반복 실행 가능 | `app/tools/test_graph.py` |
| `neo4j-queries.cypher` | 적재 MERGE 7문장·조회 템플릿 4종 | `-f` 로 일괄 실행하지 않는다(파라미터 `$rows`·`$pid`·`$at` 필요). retrieval-service 가 `// @name <이름>` 단위로 읽어 파라미터와 함께 실행 | `app/tools/test_graph.py` |

## 필드 이름 통일(ES ↔ Qdrant ↔ API)

| 필드 | ES | Qdrant payload | 의미 | API `Hit` |
|---|---|---|---|---|
| doc_id·chunk_id | keyword | keyword(doc_id 인덱스) | 문서·청크 ID(RRF 융합 키는 chunk_id) | `doc_id`·`chunk_id` |
| title | text(ko_text) + raw | 문자열 | 문서 제목·상품명 | `title` |
| body | text(ko_text) | 문자열 | 청크 본문 | `snippet`(본문 일부) |
| source | keyword | 문자열 | 발행 출처(예: `모아리빙 고객센터 정책(합성)`) — 조항 번호를 넣지 않는다 | `source` = `title` + `clause_no` 로 조립(예: "반품(청약철회) 정책 제1조") |
| clause_no | keyword | 문자열 | 조항 번호(정책만) | `source` 조립에 사용 |
| doc_type·tags·product_id | keyword | keyword 인덱스 | 필터 | `doc_type` |
| valid_from | date `yyyy-MM-dd` | datetime(`…T00:00:00+09:00`) | 유효 시작일(KST) | — |

## nori 사용자 사전(`user_dictionary_rules`)

형식: `"<명사> [<분해 1> … <분해 n>]"`(Elastic 공식 문서 analysis-nori-tokenizer). `decompound_mode: mixed` 라 분해를 준 복합어는 원형과 분해형을 모두 낸다(예: `차렵이불` → 차렵이불·차렵·이불).
단어는 시드 텍스트를 사전 없는 nori 로 `_analyze` 해 원형이 사라지는 도메인어를 찾아 넣었다(26어). 한 글자 명사(`울`)는 넣지 않는다 — `서울`·`겨울`이 `서`+`울`로 쪼개지는 부작용을 실측으로 확인했다. 소재 조건 검색은 RDB `catalog.product.materials` 가 맡는다.
