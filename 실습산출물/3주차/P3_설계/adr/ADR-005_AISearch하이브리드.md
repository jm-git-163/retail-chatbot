# ADR-005 검색 = Azure AI Search 하이브리드(ES+nori·Qdrant 통합)

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-005 (W3-P3-01) |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 · 개정 2026-11-28(Azure 실배포 결과 — 기본 질의 방식 native → split) · 개정 2026-11-28(qc R7 A5 — 반품 답에 핵심 문장이 없다는 사실 추가) · 개정 2026-11-28(qc R8 A-R8-1 — "보류돼 없음" 원인 단정 삭제: 보류된 문장의 글은 기록되지 않아 원인 모름) |
| 입력(근거) | `W3-P3-01` §4, 1주차 ADR-002(Hybrid RAG), `platform/data/es-index-kb.json`·`qdrant-kb.json`, 공식 문서(설계서 §12), 배포 증적 `../../P7_배포/evidence/2611272255/`(`screen_chat_fallback.jpg`·`live_check.json`), agent-orchestrator `app/tools/evidence.py` `tbd06_sufficient` |
| 상태 | 검증(qc-chief R4 까지 반영 + Azure 실배포 3회차 반영: 인덱스·색인·스모크 PASS, 한국어 Recall 은 미측정) · qc R9 [A] A |

## 맥락
로컬은 같은 청크를 Elasticsearch(nori, BM25)와 Qdrant(1024 Cosine)에 두 번 저장하고 앱이 RRF(k=60)로 합친다(ADR-002). Azure 운영에서는 두 저장소를 직접 운영(StatefulSet)하지 않고 관리형으로 옮겨야 하며, 키 없는 인증(RBAC)이 필요하다.

## 결정
- Azure AI Search(Basic) **인덱스 1개**(`kb-v1`)에 텍스트 필드(`ko.lucene` + 동의어 맵 `kb-synonyms`)와 벡터 필드(`content_vector`, HNSW cosine 1024)를 함께 둔다. 키 = uuid5(chunk_id)(Qdrant point id 와 같은 값).
- ~~운영 질의는 native 하이브리드(1회 요청, 서버 RRF)~~ → **개정(2026-11-28): Azure 기본 질의는 `split`**(키워드·벡터 각 1회 병렬 + 앱 RRF k=60, `HYBRID_MODE=split`). native(1회 요청, 서버 RRF)는 검색기별 순위를 읽는 소비자가 없을 때만 고르는 선택지로 남긴다 — 아래 "결정 변경 노트". 두 방식 모두 임베딩 실패 시 키워드만(`degraded=true`).
- 색인은 문서 1건 = 텍스트+벡터 한 번의 `upload`(원자적, 멱등). 데이터 이전은 덤프가 아니라 시드 재색인(임베딩 모델 변경으로 벡터 호환 안 됨).
- 인증은 Entra RBAC 만(`disableLocalAuth`): 질의 = Search Index Data Reader, 색인 Job = Data Contributor, 스키마(인덱스·동의어 맵) = 배포자(Service Contributor).

## 근거
1. 저장소 2개 → 1개로 운영 대상이 줄고, 문서 단위 원자적 쓰기로 텍스트·벡터 불일치를 막는다.
2. 계약 유지: ~~`bm25_rank`·`vector_rank` 는 nullable 이라 native 에서 null 로 둬도 계약 위반이 아니다~~ → **정정**: 형식(스키마)으로는 위반이 아니지만 의미로는 비호환이었다(아래 노트). split 은 1·2주차와 같은 순위를 채우므로 형식·의미 모두 그대로다.
3. 한국어: 사용자 지정 분석기에 nori·사용자 사전이 없으므로 언어 분석기 `ko.lucene` 을 쓰고, 사전의 복합어 분해 12줄은 동의어 맵으로 옮긴다(자동 일치 검사).

## 기각한 대안
| 대안 | 기각 이유 |
|---|---|
| ES·Qdrant 를 AKS StatefulSet 으로 유지 | 백업·패치·디스크 직접 운영, 비밀번호·키 비밀 유지 |
| Elastic Cloud(관리형 ES) + Qdrant Cloud | 업체 2곳·과금 2곳, Entra 워크로드 ID 미지원 |
| Cosmos DB(벡터) + AI Search(텍스트) | 다시 저장소 2개, 앱 RRF 유지 |
| AI Search 통합 벡터화(인덱서·스킬셋) | 원본이 시드·API 라 인덱서 데이터 원본이 없음. 다음 단계 후보 |

## 결과
- 좋아지는 것: 운영 저장소 1개, 키 0개. ~~하이브리드 왕복 1회~~ → split 이라 왕복 2회(병렬) — 개정으로 포기한 이점.
- 감수하는 것: nori 사용자 사전의 단일 토큰 등록 14줄은 대응 수단 없음(벡터가 보완) — quick_set Recall 로 잰다. 분석기는 필드 생성 후 못 바꾸므로 비교는 새 인덱스 + 환경 변수 전환.
- 후속: `ko.microsoft` 비교, 사설 엔드포인트, 시맨틱 랭커(티어·과금 확인 후).

## 결정 변경 노트(2026-11-28) — native → split

| 항목 | 내용 |
|---|---|
| 무엇이 일어났나 | Azure 실배포 3회차(RUN_TS 2611272255)에서 검색·스모크는 통과(하이브리드 hit 3, 1위 FAQ-01)했는데, 챗봇 화면은 반품 질문에도 "확인할 수 없습니다. 상담원 연결 …"만 냈다(`screen_chat_fallback.jpg`) |
| 원인 | native 는 `bm25_rank`·`vector_rank` 를 늘 null 로 돌려준다. agent-orchestrator 의 FAQ 근거 충분성 검사 `tbd06_sufficient` 는 두 순위가 모두 k 이하인 policy·faq hit 를 찾고, 모든 `vector_rank` 가 null 이면 '임베딩 실패'로 보고 `bm25_rank = 1` 을 요구한다. native 에서는 두 갈래 모두 거짓 → FAQ 에이전트가 생성 단계로 가지 않음 |
| 이 ADR 의 잘못 | 근거 2 가 계약 파일(형식)만 보고 "null 이어도 안전"이라고 판단했다. 같은 저장소의 소비자가 그 값을 판단에 쓰는지 찾지 않았다. retrieval-service 시험 112건은 서비스 하나만 보므로 잡지 못했다 |
| 결정 | Azure 오버레이 `HYBRID_MODE=split`(커밋 9a89f0c, 설정만, 코드 변경 0). 이후 S3 반품 질문에 근거 5개(POL-OMNI 제1~4조·POL-RETURN 제2조)를 붙인 답이 나옴(`screen_chat_s3_after_fix.jpg`, 같은 문장 반복은 agent 쪽 별도 수정 93177d5) — 단 질문의 핵심(온라인 구매 → 7일 안 매장 반품 가능, POL-OMNI 제1조)은 답 문장에 없음(보류 때문인지는 기록이 없어 모름 — 같은 답에서 일부 문장이 '확인 필요'로 보류됐지만 보류된 문장의 글은 trace 에 남지 않음, `workers.py:226`; 답 문장 = 준비물 제3조 + 반대 경우인 매장 구매 상품 규정 제4조 + '확인 필요' 안내, 설계서 R16) |
| 포기한 것 | 왕복 1회·서버 RRF. 시간 예산은 두 검색 병렬이라 영향이 작다고 보지만 **Azure 에서 지연을 재지는 않았다** |
| native 를 다시 켤 조건 | ① 검색기별 순위를 읽는 소비자(tbd06 등)를 순위 없이도 판단하게 바꾸거나 서버 점수를 쓰게 고침 ② agent → retrieval 실제 연결 경로로 S3 질문을 돌려 답이 나오는지 확인 |
| 교훈 | 계약 필드를 '가끔 null' 에서 '늘 null' 로 바꾸는 것은 형식 호환만으로 판단하지 않는다 — 소비자 grep + 연결 경로 실행(설계서 §4.5) |
