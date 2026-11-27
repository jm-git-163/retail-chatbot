# ADR-005 검색 = Azure AI Search 하이브리드(ES+nori·Qdrant 통합)

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-005 (W3-P3-01) |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 |
| 입력(근거) | `W3-P3-01` §4, 1주차 ADR-002(Hybrid RAG), `platform/data/es-index-kb.json`·`qdrant-kb.json`, 공식 문서(설계서 §12) |
| 상태 | 검증(qc-chief R4 까지 반영 — 클라우드 실측 전) |

## 맥락
로컬은 같은 청크를 Elasticsearch(nori, BM25)와 Qdrant(1024 Cosine)에 두 번 저장하고 앱이 RRF(k=60)로 합친다(ADR-002). Azure 운영에서는 두 저장소를 직접 운영(StatefulSet)하지 않고 관리형으로 옮겨야 하며, 키 없는 인증(RBAC)이 필요하다.

## 결정
- Azure AI Search(Basic) **인덱스 1개**(`kb-v1`)에 텍스트 필드(`ko.lucene` + 동의어 맵 `kb-synonyms`)와 벡터 필드(`content_vector`, HNSW cosine 1024)를 함께 둔다. 키 = uuid5(chunk_id)(Qdrant point id 와 같은 값).
- 운영 질의는 **native 하이브리드**(1회 요청, 서버 RRF). 로컬과 순위를 비교할 때는 **split**(키워드·벡터 각 1회 + 앱 RRF)으로 바꿀 수 있다(`HYBRID_MODE`). 두 방식 모두 임베딩 실패 시 키워드만(`degraded=true`).
- 색인은 문서 1건 = 텍스트+벡터 한 번의 `upload`(원자적, 멱등). 데이터 이전은 덤프가 아니라 시드 재색인(임베딩 모델 변경으로 벡터 호환 안 됨).
- 인증은 Entra RBAC 만(`disableLocalAuth`): 질의 = Search Index Data Reader, 색인 Job = Data Contributor, 스키마(인덱스·동의어 맵) = 배포자(Service Contributor).

## 근거
1. 저장소 2개 → 1개로 운영 대상이 줄고, 문서 단위 원자적 쓰기로 텍스트·벡터 불일치를 막는다.
2. 계약 유지: `bm25_rank`·`vector_rank` 는 nullable 이라 native 에서 null 로 둬도 계약 위반이 아니다. split 으로 1·2주차와 같은 계산을 재현할 수 있다.
3. 한국어: 사용자 지정 분석기에 nori·사용자 사전이 없으므로 언어 분석기 `ko.lucene` 을 쓰고, 사전의 복합어 분해 12줄은 동의어 맵으로 옮긴다(자동 일치 검사).

## 기각한 대안
| 대안 | 기각 이유 |
|---|---|
| ES·Qdrant 를 AKS StatefulSet 으로 유지 | 백업·패치·디스크 직접 운영, 비밀번호·키 비밀 유지 |
| Elastic Cloud(관리형 ES) + Qdrant Cloud | 업체 2곳·과금 2곳, Entra 워크로드 ID 미지원 |
| Cosmos DB(벡터) + AI Search(텍스트) | 다시 저장소 2개, 앱 RRF 유지 |
| AI Search 통합 벡터화(인덱서·스킬셋) | 원본이 시드·API 라 인덱서 데이터 원본이 없음. 다음 단계 후보 |

## 결과
- 좋아지는 것: 운영 저장소 1개, 키 0개, 하이브리드 왕복 1회.
- 감수하는 것: nori 사용자 사전의 단일 토큰 등록 14줄은 대응 수단 없음(벡터가 보완) — quick_set Recall 로 잰다. 분석기는 필드 생성 후 못 바꾸므로 비교는 새 인덱스 + 환경 변수 전환.
- 후속: `ko.microsoft` 비교, 사설 엔드포인트, 시맨틱 랭커(티어·과금 확인 후).
