# W3-P3-01 Azure 마이그레이션 설계서 — 로컬 k3d MSA → Azure(운영 구성의 실습 등급 환경)

| 항목 | 내용 |
|---|---|
| 문서 ID | W3-P3-01 |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 (개정 1: 지시 반영 — ES+nori → AI Search 하이브리드, Qdrant → AI Search 벡터 필드, Neo4j → PostgreSQL Apache AGE 평가, 관리 ID·워크로드 ID 방향별 최적화) · 개정 2: qc-chief R1(B) 반려 반영 — 토큰 재사용, 문서 단위 원자적 색인, 스키마 권한을 배포자로, KV 권한 축소, AKS 서브넷 권한, DB 첫 설정 비superuser 구조, 시간 예산, 경로 순서 고정, 동의어 갱신, simple 구문 이스케이프, 예산 경보·지출 한도 점검, 로컬 빌드 → ACR 푸시, 표현 정정 |
| 입력(근거) | `../1주차/P3_설계/W1-P3-01_아키텍처설계서.md`·`W1-P3-02_데이터설계서.md`·`adr/ADR-001~004`·`api/*.yaml`, `../2주차/P1_기획/W2-P1-01_품질기준선.md`, `app/`(2주차 복사본) 코드·매니페스트·`platform/data`, 공식 문서(§12, 2026-11-27 확인) |
| 상태 | 검증(정적·단위·AGE 실DB·배포 부품 리허설 PASS, 클라우드 실측은 배포 후 — `../P8_검증/W3-P8-01_검증.md`) |

## 0. 결론 요약

| 로컬(1·2주차) | Azure(운영 구성, 실습 등급 — §8.1) | 바뀌는 것 | 근거 |
|---|---|---|---|
| k3d(k3s v1.35) · 네임스페이스 app·data·ai | **AKS**(Free 티어, Azure CNI 오버레이, AzureLinux, OIDC 발급자 + 워크로드 ID) | 매니페스트는 그대로, 오버레이만 추가 | §3.1 · ADR-008 |
| Traefik Ingress `localhost:8080` | AKS **앱 라우팅**(관리형 NGINX) | `ingressClassName` 1줄 | §3.1 |
| 로컬 빌드 → `k3d image import` | **ACR** Basic · 로컬 `docker build`(BuildKit) → `docker push` · kubelet **관리 ID** → AcrPull | 이미지 이름 접두사 | §3.1 |
| PostgreSQL 17.2 StatefulSet | **Azure Database for PostgreSQL Flexible Server 17**(B1ms, VNet 사설 접근, Entra 인증만) | DB_URL·DB_USER, 비밀번호 없음 | §3.2 |
| **Elasticsearch 8.15.3 + nori**(BM25) | **Azure AI Search** 인덱스 `kb-v1` 텍스트 필드(`ko.lucene` + 동의어 맵) | retrieval-service 어댑터 | §4 · ADR-005 |
| **Qdrant 1.12.4**(벡터 1024, Cosine) | 같은 AI Search 인덱스의 **벡터 필드** `content_vector`(HNSW cosine 1024) + **하이브리드 질의**(서버 RRF) | 저장소 2개 → 1개 | §4 · ADR-005 |
| **Neo4j 5.26 community**(그래프 RAG) | **PostgreSQL + Apache AGE**(같은 Flexible Server, 그래프 `retail_graph`) — **평가 결과 채택**(동등성·멱등·지연 로컬 실측 PASS) | Cypher 템플릿 4종 재작성 + 실행기 | §5 · ADR-007 |
| LiteLLM → 호스트 Ollama(qwen2.5:3b·bge-m3) | LiteLLM(AKS 유지) → **Azure OpenAI**(chat 배포 + text-embedding-3-large `dimensions=1024`), Entra 토큰 | LiteLLM 설정 파일만(별칭 유지) | §3.3 |
| `.env` → K8s Secret `retail-secrets` | **Key Vault**(RBAC) → Secrets Store CSI(워크로드 ID) → 같은 이름의 Secret | 비밀 4개 → 1개(LiteLLM 내부 키) | §6.5 |
| 시드 Job(HTTP 로 색인 호출) | 색인 Job `retrieval-ingest`(쓰기 역할 ID, CLI) | 질의 파드는 읽기 권한만 | §6.3 |
| 구조화 JSON 로그(stdout) | Container Insights → Log Analytics | 없음 | §3.1 |
| (2주차 계획) Airflow DataOps DAG — 아직 미구현 | 이번에는 색인 Job 이 DAG 의 적재 태스크 자리. DAG 가 생기면 AKS 에 Helm 차트로 올리고, 태스크 파드에 같은 `retrieval-ingest` 워크로드 ID 를 준다(쓰기 권한은 DAG 태스크만) | 없음(이번 범위 밖) | §6.3 |

**ID 원칙(§6):** 파드 → Azure 는 **워크로드 ID**(서비스 계정 1개 = 사용자 할당 ID 1개 + 페더레이션 자격), 플랫폼·Azure 서비스 → Azure 는 **관리 ID**(kubelet → ACR, AKS 컨트롤 플레인 = 사용자 할당(서브넷 권한을 미리 주려고), AI Search = 시스템 할당), CI → Azure 는 **워크로드 ID 페더레이션(GitHub OIDC)**, 사람 → Azure 는 Entra ID(AKS Azure RBAC). AI Search·Azure OpenAI 키 인증, PostgreSQL 비밀번호 인증, ACR 관리자 계정, AKS 로컬 계정은 **모두 끈다**.

**API 계약은 바꾸지 않는다.** `retrieval.yaml`·`chat.yaml`·`catalog.yaml`·`agent.yaml` 그대로 — 백엔드는 환경 변수(`SEARCH_BACKEND`·`GRAPH_BACKEND`)로 고르므로 같은 이미지가 로컬(elastic+neo4j)과 Azure(azure+age) 양쪽에서 돈다. 되돌리기 = 환경 변수 원복.

## 1. 분석 범위와 방법

| 분석 대상 | 경로 | 본 것 |
|---|---|---|
| 아키텍처·데이터·에이전트 설계 | `../1주차/P3_설계/W1-P3-01~04`, `adr/ADR-001~004` | 서비스 책임·포트·시간 예산(툴 1회 5초, embed 4초), 그래프 템플릿 의미 |
| API 계약 | `P3_설계/api/*.yaml`(1주차 정본 복사) | `Hit.bm25_rank·vector_rank` 는 nullable, `Health` 키 3종 |
| 매니페스트 | `app/platform/k8s/base/**`, `overlays/local` | 이미지 태그·환경 변수·Secret 키 4종(POSTGRES_USER/PASSWORD·NEO4J_PASSWORD·LITELLM_MASTER_KEY·OLLAMA_BASE_URL) |
| 데이터 정의 | `app/platform/data/es-index-kb.json`·`qdrant-kb.json`·`neo4j-*.cypher` | nori `mixed` + 사용자 사전 26줄(복합어 분해 규칙 12줄), 벡터 1024 Cosine, 페이로드 인덱스 5개, 제약 5·인덱스 3 |
| 코드 | `app/services/*`(Spring 3종, Python 2종, Vue 1종) | 저장소 접근은 retrieval-service `stores.py` 의 프로토콜 4개(Keyword·Vector·Graph·Embedder)로만 → 어댑터 교체 지점 |
| 품질 기준선 | `../2주차/P1_기획/W2-P1-01_품질기준선.md` | 이전 후 같은 20문항(quick_set)으로 비교할 기준 |

**버전 기록:** 지시문에는 "Elasticsearch 9.5.6 · Qdrant 1.20.1" 로 적혀 있으나, 이 저장소의 실제 고정 버전(R-1)은 이미지 `retail/es-nori:8.15.3`(클라이언트 `elasticsearch==8.15.1`)·`qdrant/qdrant:v1.12.4`(클라이언트 `qdrant-client==1.12.2`)·`neo4j:5.26.33-community`·`postgres:17.2-alpine`·`litellm:v1.108.8` 이다. 대응 설계는 ES 의 BM25·nori 분석기, Qdrant 의 HNSW·Cosine·페이로드 필터라는 **기능 단위**로 했다. 9.x·1.20 계열에서 인덱스 정의 키가 같은지는 **확인하지 않았다**(이 저장소에 그 버전이 없음) — Azure 쪽 정의(`aisearch-*.json`)는 기능 단위라 영향받지 않고, 로컬 정의 파일만 버전에 맞춰 다시 볼 대상이다.

## 2. 현재(로컬) 구성

```
브라우저 → Traefik(:8080) ─┬─ / → web(Vue+nginx)
                           └─ /api → api-gateway(SCG) ─┬─ chat-service(Spring AI) ─ SSE ─ agent-orchestrator(LangGraph)
                                                       └─ catalog-service(JPA)            ├─ retrieval-service ─ ES(nori) · Qdrant · Neo4j
                                                                                           └─ ai-gateway(LiteLLM) → 호스트 Ollama
PostgreSQL(catalog·chat 스키마) ← catalog-service·chat-service(Flyway)
```

| 구성요소 | 이미지/버전 | 네임스페이스 | 소유 데이터 | 인증(로컬) |
|---|---|---|---|---|
| web | `retail/web`(nginx) | app | — | — |
| api-gateway | Spring Cloud Gateway | app | — | — |
| chat-service | Spring Boot + Spring AI | app | `chat` 스키마 | DB 비밀번호, LiteLLM 키 |
| catalog-service | Spring Boot + JPA | app | `catalog` 스키마(정본) | DB 비밀번호 |
| agent-orchestrator | FastAPI + LangGraph | app | 체크포인트(메모리) | LiteLLM 키 |
| retrieval-service | FastAPI | app | 파생 색인(kb)·그래프 | LiteLLM 키, Neo4j 비밀번호 |
| postgres | `postgres:17.2-alpine` | data | catalog·chat | 비밀번호 |
| elasticsearch | `retail/es-nori:8.15.3` | data | `kb-v1`(별칭 kb) | 보안 끔 |
| qdrant | `qdrant/qdrant:v1.12.4` | data | `kb_v1`(별칭 kb) | 없음 |
| neo4j | `neo4j:5.26.33-community` | data | 상품 그래프 | 비밀번호 |
| ai-gateway | `litellm:v1.108.8` | ai | 사용량 로그 | 마스터 키 |

## 3. 대응 설계(로컬 → Azure)

### 3.1 컴퓨트·네트워크·레지스트리

| 결정 | 이유 | 기각한 대안 |
|---|---|---|
| **AKS**(Free 티어, 노드 2 × Standard_D2as_v5, AzureLinux, Azure CNI 오버레이) | ① 1·2주차 kustomize 매니페스트를 오버레이로 재사용(앱 매니페스트 원본 수정 0) ② 서비스 계정 단위 **워크로드 ID** 로 최소 권한(단, Container Apps 의 앱 단위 관리 ID 로도 같은 효과 — 결정 근거는 ①·③, ADR-008) ③ LiteLLM·LangGraph 같은 장기 실행 파드, 나중에 GPU 노드풀(자체 모델) 추가 여지 | **Container Apps**: 운영 부담은 더 작지만 kustomize 재사용 불가(앱별 정의 새로 작성). 앱 단위 관리 ID 로도 같은 최소 권한이 가능하므로 ID 는 기각 사유가 아님 → ADR-008. **App Service**: 6+1 서비스 MSA·내부 통신에 부적합 |
| 앱 라우팅 애드온(관리형 NGINX) | Traefik 와 같은 Ingress 리소스, 패치 1줄 | Application Gateway for Containers(비용·설정 증가, 이번 규모에 과함) |
| VNet `10.40.0.0/16`: `snet-aks`(/20), `snet-pg`(/24, PostgreSQL 위임) + 사설 DNS 영역 | DB 를 인터넷에 노출하지 않음 | PostgreSQL 공개 접근 + 방화벽(간단하지만 노출) |
| ACR Basic, 관리자 계정 끔, 로컬 BuildKit 빌드 → 푸시(`az acr login` = Entra 토큰) | Spring 3종 Dockerfile 이 BuildKit 전용 `RUN --mount=type=cache` 를 쓰므로 ACR 작업(`az acr build`) 대신 로컬 Docker 로 같은 빌드를 재현. 이미지 pull 은 **kubelet 관리 ID**(AcrPull) | 파드별 pull 비밀(비밀이 늘어남), `az acr build`(BuildKit 문법 지원 여부 미확인 — R1) |
| Container Insights → Log Analytics(30일) | 기존 JSON 로그(ts·level·service·requestId)를 그대로 수집 | 별도 로그 스택 |

### 3.2 PostgreSQL

| 항목 | 로컬 | Azure | 비고 |
|---|---|---|---|
| 버전 | 17.2 | Flexible Server **17** | 같은 주 버전 → Flyway V1 그대로. AGE 1.7.1 지원 버전 |
| 인증 | 비밀번호(Secret) | **Entra 만**(`passwordAuth: Disabled`) | 앱 = 워크로드 ID 토큰을 비밀번호로(§6.4) |
| 계정 | `retail` 1개(모든 서비스 공유) | 관리 ID 별 역할 4개: catalog·chat(자기 스키마 소유), retrieval(그래프 읽기), ingest(그래프 쓰기) | `postgres-bootstrap.sql` |
| 네트워크 | 클러스터 내부 | VNet 위임 서브넷, 공개 접근 끔 | |
| 확장 | — | `azure.extensions=AGE`, `shared_preload_libraries=age`(재시작) | Azure 에서는 `LOAD 'age'` 금지(권한 오류) — 실행기가 실패를 무시 |
| 데이터 이전 | — | **덤프·복원하지 않음.** catalog 는 `SEED_ON_START`(멱등 upsert), chat 은 대화 기록이라 새로 시작 | 운영 데이터가 생긴 뒤라면 `pg_dump`/Azure DMS |

### 3.3 AI 게이트웨이·모델

| 별칭(앱이 부르는 이름) | 로컬 | Azure | 차이 |
|---|---|---|---|
| `chat-small`·`chat-large` | Ollama qwen2.5:3b | Azure OpenAI 배포 `chat`(기본 gpt-4.1-mini — 지역 제공 여부 배포 전 확인) | 품질↑, 토큰 과금 |
| `embed` | Ollama bge-m3(1024) | `text-embedding-3-large`, **dimensions=1024** | 차원은 같지만 **모델이 달라 벡터 호환 안 됨 → 재색인 필수**(§4.6) |

LiteLLM 은 그대로 둔다(별칭·폴백·사용량 기록·시간 예산이 1주차 설계 §4 그대로 유지). 인증은 `enable_azure_ad_token_refresh: true` — 키 없이 Entra 토큰(DefaultAzureCredential → 웹훅이 넣은 워크로드 ID 환경 변수). 대안 APIM AI 게이트웨이는 관리형이지만 별칭·폴백 설정을 새로 짜야 하고 Developer 티어 이상 비용이 들어 다음 단계로 미룬다.

## 4. 검색 이전 — Elasticsearch(nori) + Qdrant → Azure AI Search 하이브리드

### 4.1 인덱스 1개로 합친다

로컬은 같은 청크를 ES(텍스트)와 Qdrant(벡터)에 **두 번** 저장하고 앱 코드가 RRF(k=60)로 합친다(ADR-002). AI Search 는 한 문서에 텍스트 필드와 벡터 필드를 함께 두고 한 번의 질의로 하이브리드(서버 측 RRF)를 한다 → 저장소 2개가 1개로 준다. 두 저장소 간 불일치(한쪽만 색인됨)는 **문서 1건을 텍스트+벡터 한 번의 `upload` 로 쓰는 구현**(§4.4)으로 막는다 — 저장소가 하나라서 저절로 사라지는 것이 아니다(R1 정정).

| ES 필드(`es-index-kb.json`) | Qdrant 페이로드(`qdrant-kb.json`) | AI Search 필드(`aisearch-index-kb.json`) | 속성 |
|---|---|---|---|
| `_id` = chunk_id | point id = uuid5(chunk_id) | **`id`(키)** = uuid5(chunk_id) | 키 규칙(영문·숫자·`-`·`_`·`=`) — chunk_id(`POL-OMNI#제1조`)는 `#`·한글 때문에 키 불가 |
| chunk_id·doc_id(keyword) | 같음(keyword 인덱스) | `chunk_id`·`doc_id` Edm.String | filterable |
| title·body(text, ko_text=nori) | 같음 | `title`·`body` | searchable, **`ko.lucene`**, `synonymMaps: [kb-synonyms]` |
| doc_type·source·clause_no·product_id(keyword) | doc_type·product_id 인덱스 | 같은 이름 Edm.String | filterable |
| tags(keyword 배열) | tags 인덱스 | `tags` Collection(Edm.String) | filterable·facetable |
| valid_from(date `yyyy-MM-dd`) | datetime(KST 자정) | `valid_from` Edm.DateTimeOffset | 색인 때 `T00:00:00+09:00` 붙임 |
| — | vector 1024 Cosine | **`content_vector`** Collection(Edm.Single), dimensions 1024 | HNSW m=4·efConstruction=400·efSearch=500·**cosine**, retrievable=false·stored=false(저장 공간 절약) |

검사: `tests/test_azure_search.py::test_index_definition_matches_es_and_qdrant` — ES 매핑 필드 ⊆ AI Search 필드, Qdrant 페이로드 인덱스 → filterable, 차원·거리 일치.

### 4.2 한국어 분석 — nori → `ko.lucene` + 동의어 맵

| nori 설정 | AI Search 대응 | 남는 차이(위험) |
|---|---|---|
| `nori_tokenizer`, `decompound_mode: mixed`(복합어 원형 + 분해형 모두 색인) | 언어 분석기 `ko.lucene`(Apache Lucene 언어 분석기 기반) — 사용자 지정 분석기에는 nori 토크나이저·사용자 사전이 **없다**(공식 문서 확인) | 형태소 분해 결과가 nori mixed 와 다를 수 있음 |
| 사용자 사전 중 **복합어 분해 규칙 12줄**(예: `차렵이불 차렵 이불`, `청약철회 청약 철회`) | **동의어 맵 `kb-synonyms`(Solr 형식) 12줄**: `차렵이불, 차렵 이불` — 붙여 쓴 질의와 띄어 쓴 질의가 서로를 찾음 | 동의어는 질의 시점 확장(색인 토큰은 분석기 결과 그대로) |
| 사용자 사전 중 **단일 토큰 등록 14줄**(예: `린넨`, `워셔블`, `슬랙스`) — 잘못 쪼개지지 않게 막는 규칙 | 대응 수단 없음 | 신조어·외래어가 쪼개지면 BM25 순위가 떨어질 수 있음 → **벡터 쪽이 보완**(하이브리드), 영향은 §10 의 quick_set Recall 로 잰다 |
| `nori_part_of_speech`(조사·어미 제거), `lowercase` | `ko.lucene` 이 품사 필터·소문자화를 포함 — 확인 필요: 공식 문서는 "Lucene 언어 분석기" 라고만 적고 nori 라는 이름은 쓰지 않음 | 실측 대상 |

- 동의어 맵은 `es-index-kb.json` 의 규칙에서 **기계적으로 만든다**(`test_synonyms_cover_every_es_compound_rule` 가 12줄 일치를 검사) → 사전을 고치면 테스트가 동의어 파일 갱신을 강제한다.
- 비교 후보 `ko.microsoft`(Microsoft 자연어 분석기)는 실측 뒤 고른다: 인덱스 2개(`kb-v1`·`kb-v1-ms`)를 같은 데이터로 만들어 quick_set S3(정책 FAQ) 5문항 Recall@5 를 비교 — 분석기는 필드 생성 후 바꿀 수 없으므로 **새 인덱스 + 환경 변수 `AZURE_SEARCH_INDEX` 전환**으로만 바꾼다.

### 4.3 하이브리드 질의 — split / native 두 방식

| | split(로컬과 같은 방식) | **native(Azure 기본)** |
|---|---|---|
| 요청 | 키워드 1회(`search`) + 벡터 1회(`vectorQueries`) 병렬 → 앱이 RRF(k=60) | **1회**: `search` + `vectorQueries[{kind:vector, k, fields:content_vector}]` → 서버가 RRF |
| `bm25_rank`·`vector_rank` | 채움(검색기별 순위, 평가·디버깅용) | `null`(계약상 nullable — 응답에 검색기별 순위 없음) |
| 임베딩 실패 | 벡터 쪽만 빠짐 → BM25 만, `degraded=true` | 같은 의미: 키워드 질의로 바꿔 `degraded=true` |
| 시간 예산 | 두 검색 병렬, 각 `search_timeout_s` | 임베딩 → 검색이 순서대로라 **합계**를 `search_timeout_s`(4.5초, 툴 1회 5초 안) 안에 — 검색에는 남은 시간만 준다(R1, 시험 `test_native_respects_total_time_budget`) |
| 검색 서비스 실패 | 503 `ES_UNAVAILABLE`(계약의 코드 이름 유지) | 같음 |
| 왕복 | 2회(병렬) | 1회 |
| 용도 | 이전 직후 로컬과 순위 비교·회귀 분석 | 운영 |

질의어는 simple 구문의 연산자 문자(`+ - & | ! ( ) { } [ ] ^ " ~ * ? : \ /`)를 `\` 로 이스케이프한다 — ES `multi_match` 처럼 글자 그대로 찾게(R1). 필터는 OData 로 바꾼다: `doc_type eq 'policy' and tags/any(t: search.in(t, '반품|교환', '|'))` — tags 는 "하나라도 일치"(ES `terms`·Qdrant `MatchAny` 와 같은 의미), 구분자 `|` 로 쉼표·공백이 든 태그도 안전. 작은따옴표는 `''` 로 이스케이프.

### 4.4 색인

- 문서 1건 = 텍스트 + 벡터를 **한 번의 `upload`** 로 쓴다(같은 키면 통째로 교체 → 멱등, 옛 필드가 남지 않음). `service.ingest_seed` 의 흐름(ES 색인 → Qdrant upsert)은 그대로 두고, 키워드 쪽 `index_docs` 는 검사만, 실제 쓰기는 벡터 쪽 `upsert` 가 페이로드(ES 필드 전부) + 벡터로 한다 → 색인 도중 실패해도 '벡터 없는 문서'가 남지 않는다(시험 `test_write_is_atomic_per_document`).
- 별칭(kb → kb-v1): AI Search 의 인덱스 별칭은 정식 기능이 아니므로 쓰지 않고, 재색인은 새 인덱스(`kb-v2`)를 만든 뒤 `AZURE_SEARCH_INDEX` 를 바꾸는 청-녹 전환으로 한다.
- 인증: 질의 파드 = `Search Index Data Reader`, 색인 Job = `Search Index Data Contributor`(데이터만). **인덱스·동의어 맵(스키마)은 배포자**(`Search Service Contributor`, deploy-azure.ps1 7단계)가 만든다 — 서비스 설정 권한을 파드에 주지 않는다(R1: 권한 상승 경로 제거). 동의어 맵은 배포 때마다 덮어써 사전 변경이 반영된다. 서비스의 키 인증은 끈다(`disableLocalAuth: true`).

### 4.5 계약 호환 규칙

- `/healthz` 응답 키(`elasticsearch`·`qdrant`·`neo4j`)는 계약이라 이름을 바꾸지 않는다. Azure 백엔드에서는 앞의 둘 = AI Search 인덱스, `neo4j` = PostgreSQL+AGE 그래프 상태를 뜻한다(운영 문서에 명시).
- `/ingest/seed` 는 질의 파드에서 `INGEST_ENABLED=false` 면 403 `INGEST_DISABLED`(계약 추가 응답 — 로컬 기본값은 true 라 기존 동작 그대로).

### 4.6 데이터 이전 = 재색인

ES·Qdrant 데이터는 덤프하지 않는다. ① 원본은 시드(`data/seed`)·catalog 이고 색인은 파생물이며 ② 임베딩 모델이 bge-m3 → text-embedding-3-large 로 바뀌어 **기존 벡터는 새 질의 벡터와 비교할 수 없다**. 색인 Job 한 번(시드 기준 청크 수십 개)으로 끝난다.

## 5. 그래프 이전 평가 — Neo4j community → PostgreSQL + Apache AGE

### 5.1 평가 기준

| # | 기준 | 통과선 | 결과 |
|---|---|---|---|
| G1 | 기능 동등: 조회 템플릿 4종이 같은 시드에서 같은 사실(주어·관계·목적어·상태·범위)을 돌려줌 | 시드에서 직접 계산한 정답과 100% 일치(3개 기준일) | **PASS** — 3개 기준일 × 4템플릿 × 모든 대상 ID 일치, 모든 직접 대상 쌍에서 직접 경로가 `paths[0]`(AGE 1.7.0, W3-P8-01 V4, RUN_TS 2611271820) |
| G2 | 적재 멱등: MERGE 2회 후 노드·관계 수 동일 | 일치 | **PASS** — 노드 5종·관계 5종 수 = 시드, 2회 후 동일. 비superuser 권한 구조에서도 적재·읽기 PASS(V4b) |
| G3 | 지연: 템플릿 1회 p95 | < `GRAPH_TIMEOUT_S` 4초(시간 예산), 목표 < 100ms | **PASS(로컬)** — p95: product_promotions 1.36ms · category_promotions 2.10ms · product_co_purchase 7.51ms · brand_stores 1.39ms(최대 307ms = 첫 호출 계획 수립). 잠금 대기·연결 포함 시간 상한 시험 PASS. Azure B1ms·네트워크 왕복은 V8 에서 다시 잰다 |
| G4 | 결과 직렬화: 응답이 계약 `Fact` 스키마 | JSON 기본형 | 단위 시험 PASS(agtype 해석) |
| G5 | 운영: 관리형(백업·패치·HA 선택), Entra 인증 | 예 | **설계상 예(실측 전)** — Flexible Server 의 백업·패치·Entra 는 문서 기능, 이 프로젝트에서 동작은 V8(배포 후) 에서 확인 |
| G6 | 비용: 추가 서버 | 0 | 0 — catalog·chat 과 **같은 서버**의 같은 DB |
| G7 | 이식 비용 | 서비스 코드 변경 ≤ 어댑터 1개 | 어댑터 1개 + 템플릿 파일 1개, `service.py` 그래프 로직 변경 0 |

### 5.2 Cypher 호환 표(근거: Apache AGE 매뉴얼, 2026-11-27)

| Neo4j 템플릿에서 쓰는 기능 | AGE | 바꾼 방법(`age-queries.cypher`) |
|---|---|---|
| `CALL (p) { … UNION … }` 서브쿼리(product_promotions·category_promotions) | `CALL {}` 는 **구문 오류(AGE 1.7.0 실측)**. `UNION` 자체는 동작(실측) — 증적 `../P8_검증/evidence/W3-P8-01_age_union_call_2611271835.txt` — 서브쿼리 없이는 상품별 경로 묶음에 쓰기 어려워 쓰지 않음 | MATCH 한 번으로 직접 대상·카테고리 경유를 함께 찾고 `id(t) = id(p)` 로 경로를 나눈 뒤 `CASE` 로 경로 문자열 생성, `ORDER BY route` 후 `collect` — 직접 경로가 `paths[0]`(Neo4j UNION 순서와 같게) |
| `date()`·`datetime({timezone:'Asia/Seoul'})` | 시간 함수 없음 | 프로모션 시작·종료일을 `'yyyy-MM-dd'` **문자열**로 저장(사전순 = 날짜순), 오늘 날짜는 실행기가 `at` → KST 날짜 `$today` 로 바꿔 넘김(`stores_age.age_params`) |
| `OPTIONAL MATCH` + `coalesce` 로 대상 1개(ingest_promotion_targets) | — | `MATCH (t) WHERE (label(t)='Product' AND t.id = r.product_id) OR (label(t)='Category' AND …)` |
| `MERGE`·`UNWIND`·`WITH`·`collect`·`DISTINCT`·`ORDER BY` | 지원 | 그대로 |
| 무방향 관계 `-[:PAIRS_WITH]-` | 지원 | 그대로 |
| 매개변수 `$pid` | prepared statement 의 `$1`(agtype 맵)로만 | 실행기: `SELECT * FROM ag_catalog.cypher('retail_graph', $$ … $$, %s) AS (열 agtype…)` — psycopg 3 서버 측 바인딩으로 `%s` → `$1` |
| `CREATE CONSTRAINT … IS UNIQUE` | Cypher DDL 없음 | `age-schema.sql`: 레이블 테이블에 `CREATE UNIQUE INDEX … (agtype_access_operator(properties,'"id"'))` 5개 + 조회용 GIN(properties) 5개 |
| RETURN 열 이름 | SQL 열 정의 필요 | 모든 RETURN 항목에 `AS 별칭` 규칙 → 실행기가 별칭으로 `AS ("subject" agtype, …)` 생성(누락 시 기동 실패) |

### 5.3 실행기 설계(`stores_age.py`)

- `GraphStore.run(statement, params)` 프로토콜 그대로 → `service.graph_search`·`ingest_seed`·`warmup` 수정 없음. 이름(@name)이 같은 문장 파일만 갈아 끼운다.
- `/*sql*/` 로 시작하는 문장은 SQL 로 실행(그래프·레이블·인덱스 DDL). 식별자(그래프 이름)는 정규식으로 검사해 SQL 주입을 막는다.
- 결과 agtype 텍스트 → JSON 해석(숫자 꼬리표 `::numeric` 은 문자열 밖에서만 제거).
- 연결 1개 + 잠금(템플릿 질의는 ms 단위, 그래프 질의 동시성 낮음). 45분마다 재연결(Entra 토큰 1시간). 오류가 나면 연결을 버리고 다음 호출이 다시 연결.
- 인증: `PG_AUTH=entra` 면 워크로드 ID 토큰(스코프 `https://ossrdbms-aad.database.windows.net/.default`)을 비밀번호로.

### 5.4 대안 비교와 판단

| 대안 | 장점 | 단점 | 판단 |
|---|---|---|---|
| **PostgreSQL + AGE**(같은 서버) | 추가 비용 0, Entra·백업·VNet 을 catalog 와 공유, openCypher 유지 | Cypher 부분집합(서브쿼리·시간 함수 없음), 커뮤니티 규모 작음 | **채택**(로컬 G1~G3 PASS) — Azure 실측(V8)에서 G3 재확인 |
| Neo4j AuraDB(관리형) | 템플릿 수정 0 | 별도 업체·과금, Entra 워크로드 ID 미지원(비밀번호 비밀 남음), VNet 사설 연결 제약 | 기각(비밀이 다시 생김) |
| Neo4j community 를 AKS StatefulSet 으로 | 수정 0 | 백업·패치·디스크를 직접 운영, 비밀번호 비밀 | 기각(관리형 원칙 위배) |
| Cosmos DB for Apache Gremlin | 관리형·Entra | 쿼리 언어 전면 재작성(Gremlin), 비용 | 기각 |
| **평범한 SQL**(색인 Job 이 그래프 스키마 안에 만드는 관계 표 + 조인) | 템플릿 4종이 모두 고정 1~2홉이라 조인 2~3개로 표현 가능, 가장 단순. catalog 스키마를 직접 읽지 않는다(서비스별 데이터 소유 원칙 §6.2 — R1 정정) | "그래프 RAG" 의 경로 표현·확장성(가변 홉)을 잃음 | **폴백**: AGE 가 G1·G3 에 실패하면 같은 `GraphStore` 자리에 SQL 판을 둔다 |

## 6. ID·보안 설계 — 관리 ID 와 워크로드 ID 를 방향별로

### 6.1 방향별 원칙

| 호출 방향 | 방식 | 이유 | 이 설계의 적용 |
|---|---|---|---|
| **파드(앱) → Azure 데이터 서비스** | **워크로드 ID**(사용자 할당 ID + 페더레이션 자격, 서비스 계정 단위) | 같은 노드의 다른 파드와 권한이 섞이지 않음(노드 관리 ID 공유는 폭발 반경이 노드 전체), 비밀 없음, 파드 ID(구 방식)는 지원 종료 | retrieval·ingest·chat·catalog·ai-gateway 5개 |
| **플랫폼(노드) → Azure** | **관리 ID**(kubelet ID) | 이미지 pull 은 파드가 아니라 노드(kubelet)가 함 | kubelet → ACR `AcrPull` |
| **AKS 컨트롤 플레인 → Azure** | **사용자 할당** 관리 ID(`id-retail-aks-cp`) | 사용자 지정 서브넷에 LB·NIC 를 붙이려면 그 서브넷의 Network Contributor 가 클러스터 생성 **전에** 필요 — 시스템 할당은 클러스터와 함께 생겨 미리 권한을 줄 수 없음(R1) | `aksSubnetRole` → AKS `dependsOn` |
| **Azure 서비스 → Azure 서비스** | 시스템 할당 관리 ID | 서비스 수명과 같이 생기고 지워짐 | AI Search 시스템 ID(다음 단계: 통합 벡터화 시 → Azure OpenAI `Cognitive Services OpenAI User`) |
| **CI(GitHub Actions) → Azure** | **워크로드 ID 페더레이션**(OIDC, 비밀 없음) | 저장소·브랜치 단위로 신뢰 범위 제한 | `deploy` 환경 subject 로 한정(§9) |
| **사람 → Azure** | Entra ID + Azure RBAC | 로컬 계정·공유 비밀번호 없음 | AKS `disableLocalAccounts`·Azure RBAC, PostgreSQL Entra 관리자, Key Vault RBAC |
| 클러스터 내부 서비스 ↔ 서비스 | Azure ID 불필요 | 클러스터 네트워크 안 | (다음 단계) NetworkPolicy 로 ns 간 허용 목록 |

### 6.2 ID 별 권한(최소 권한)

| 사용자 할당 ID | 서비스 계정(ns) | 역할(범위) | 하지 못하는 것 |
|---|---|---|---|
| `id-retail-retrieval` | `retrieval-service`(app) | Search Index Data **Reader**(검색 서비스), PostgreSQL: AGE 카탈로그 읽기 + 그래프 스키마 SELECT(색인 Job 이 소유자로서 부여), Key Vault Secrets User(CSI 마운트) | 색인·인덱스 생성, 그래프 쓰기 |
| `id-retail-ingest` | `retrieval-ingest`(app) | Search Index Data **Contributor**(데이터만), PostgreSQL: DB CREATE(그래프 스키마 생성)·AGE 카탈로그 쓰기 → 그래프 소유 | 검색 서비스 설정·인덱스 정의 변경, Key Vault, 다른 서비스 스키마 |
| `id-retail-chat` | `chat-service`(app) | PostgreSQL: DB CREATE → Flyway 가 `chat` 스키마를 직접 만들어 소유 | catalog 스키마·검색·Key Vault(동기화된 Secret 만 읽음) |
| `id-retail-catalog` | `catalog-service`(app) | PostgreSQL: DB CREATE → Flyway 가 `catalog` 스키마를 직접 만들어 소유 | 그 밖 전부 |
| `id-retail-gateway` | `ai-gateway`(ai) | Cognitive Services **OpenAI User**(Azure OpenAI), Key Vault Secrets User | 모델 배포 변경 |
| kubelet ID | (노드) | AcrPull(ACR) | — |
| `id-retail-aks-cp` | (컨트롤 플레인) | Network Contributor(`snet-aks` 서브넷만) | — |
| 배포자(사람) | — | AKS RBAC Cluster Admin, Search Service Contributor + Index Data Contributor, Key Vault Secrets Officer, PostgreSQL Entra 관리자 | — |

페더레이션 자격 subject = `system:serviceaccount:<ns>:<sa>`, audience = `api://AzureADTokenExchange`, 발급자 = AKS OIDC 발급자 URL. Bicep 의 `workloads` 배열과 오버레이 `serviceaccounts.yaml` 이 같은 목록인지 `test_bicep_federated_subjects_match_service_accounts` 가 검사한다.

### 6.3 질의/색인 분리

로컬은 retrieval-service 가 `/ingest/seed` 로 색인까지 한다. Azure 에서 같은 파드에 쓰기 역할을 주면 질의 경로가 뚫렸을 때 색인을 지우거나 오염시킬 수 있다 → 같은 이미지를 **진입점만 다른 Job**(`python -m retrieval_service.ingest_cli`, 서비스 계정 `retrieval-ingest`)으로 돌리고, 질의 파드는 `INGEST_ENABLED=false` + 읽기 역할만.

### 6.4 서비스별 인증 구현

| 서비스 | 구현 | 코드 변경 |
|---|---|---|
| retrieval-service(Python) | `identity.TokenProvider` — `AZURE_FEDERATED_TOKEN_FILE` 이 있으면 `WorkloadIdentityCredential`, 아니면 `DefaultAzureCredential`. AI Search 스코프 `https://search.azure.com/.default`, PostgreSQL 스코프 `https://ossrdbms-aad.database.windows.net/.default`, 만료 5분 전까지 재사용 | 어댑터 3파일 |
| chat-service·catalog-service(Spring) | JDBC 인증 플러그인 `com.azure:azure-identity-extensions:1.3.1`(런타임 의존성) — `DB_URL` 에 `authenticationPluginClassName=com.azure.identity.extensions.jdbc.postgresql.AzurePostgresqlAuthenticationPlugin`, `DB_USER` = 관리 ID 이름, 비밀번호 없음 | **0줄**(build.gradle 의존성 1줄). Spring Boot 4.1 과 Spring Cloud Azure 의 호환 확인 부담을 피하려고 스타터 대신 플러그인 |
| ai-gateway(LiteLLM) | `enable_azure_ad_token_refresh: true` | 설정 파일 |
| agent-orchestrator·api-gateway·web | Azure 를 직접 부르지 않음 | 0 |

### 6.5 비밀

| 로컬 비밀(.env → Secret) | Azure |
|---|---|
| POSTGRES_USER·POSTGRES_PASSWORD | **없앰**(Entra 토큰) |
| NEO4J_PASSWORD | **없앰**(Neo4j 자체가 없어짐) |
| OLLAMA_BASE_URL | **없앰**(Azure OpenAI 엔드포인트는 비밀 아님 — 환경 변수) |
| LITELLM_MASTER_KEY | **Key Vault** `LITELLM-MASTER-KEY`(배포 때 GUID 로 생성, 값은 Key Vault 에만) → CSI 드라이버가 워크로드 ID 로 읽어 Secret `retail-secrets` 로 동기화(앱 매니페스트의 secretKeyRef 그대로). Key Vault 읽기 권한은 **마운트하는 파드 ID 2개**(retrieval·gateway)만 — chat·ingest 는 동기화된 Secret 만 읽는다(R1) |

남는 1개(내부 서비스 → LiteLLM 키)는 클러스터 안 호출 인증용이다. 다음 단계에서 APIM AI 게이트웨이(관리 ID 인증)로 바꾸면 0개가 된다.

### 6.6 네트워크

PostgreSQL 은 VNet 사설 접근만(공개 끔). AI Search·Azure OpenAI·Key Vault 는 이번 단계에서 공개 엔드포인트 + **RBAC 전용**(키 인증 끔)이며, 사설 엔드포인트(각 서비스 + 사설 DNS)는 §11 다음 단계다. AKS 로컬 계정을 끄고 Entra + Azure RBAC 로만 접근한다(배포자에게 `Azure Kubernetes Service RBAC Cluster Admin`).

## 7. 서비스별 변경 요약

| 서비스 | 변경 | 파일 |
|---|---|---|
| retrieval-service | 백엔드 선택(`SEARCH_BACKEND`·`GRAPH_BACKEND`·`HYBRID_MODE`), AI Search 어댑터, AGE 어댑터, Entra 토큰, 색인 CLI, native 하이브리드 경로 | `config.py`·`app.py`·`service.py`(native 함수 추가)·`identity.py`·`stores_azure.py`·`stores_age.py`·`ingest_cli.py`, 의존성 `azure-identity==1.27.0`·`psycopg[binary]==3.3.9` |
| chat-service·catalog-service | 런타임 의존성 1줄, 환경 변수(오버레이) | `build.gradle` |
| ai-gateway | Azure 설정 파일 | `overlays/azure/templates/litellm-azure.yaml` |
| 플랫폼 데이터 | AI Search 인덱스·동의어 맵, AGE 문장·스키마 | `platform/data/aisearch-*.json`, `age-queries.cypher`, `age-schema.sql` |
| 인프라 | Bicep, DB 첫 설정 SQL, 배포·정리 스크립트, 오버레이 렌더러 | `platform/azure/*`, `platform/k8s/overlays/azure/templates/*` |
| web·api-gateway·agent-orchestrator | 없음(이미지 레지스트리만) | — |

## 8. 비용·과금 안전(월, 추정 — 배포 전 Azure 가격 계산기로 확인)

### 8.0 과금 안전 장치(3겹)
1. **지출 한도 점검**: deploy-azure.ps1 0단계가 구독의 `subscriptionPolicies.spendingLimit` 을 읽어 `On`(크레딧 소진 시 서비스 자동 정지 — 카드로 넘어가지 않음)이 아니면 **배포를 멈춘다**.
2. **예산 경보**: Bicep `budget`(리소스 그룹, 월) 50·80·100%(실제)·100%(예측)에서 배포자 메일. 경보는 알림일 뿐 차단은 1이 한다.
3. **정리 기한**: 발표 직후(늦어도 1주) `teardown-azure.ps1`. 남은 과금 대상 확인은 `-Check`.

### 8.1 실습 등급과 운영 등급
이 배포는 "운영 형태를 갖춘 실습 환경"이다. SLA 가 있는 운영 등급으로 올릴 때 바꿀 것: AKS **Standard** 티어 + 가용성 영역 노드 3개, PostgreSQL **General Purpose** + 영역 중복 HA, AI Search **S1 이상 복제본 2(읽기 SLA)·3(읽기·쓰기 SLA)**, 사설 엔드포인트(§6.6). 지금 SKU(AKS Free·Burstable B1ms·Search Basic 복제 1)는 비용 최소화가 목적이며 SLA 를 주지 않는다(R1 정정).

출처 없는 금액은 쓰지 않는다. 과금 단위와 크기만 적고, 금액은 배포 전 [가격 계산기](https://azure.microsoft.com/pricing/calculator/)로 `koreacentral` 기준 확인해 `P7_배포/evidence` 에 남긴다.

| 리소스 | SKU | 과금 단위 | 비고 |
|---|---|---|---|
| AKS | Free 티어(컨트롤 플레인 무료) + D2as_v5 × 2 | 노드 VM 시간 | 가장 큰 항목. 실습 뒤 즉시 삭제 |
| Azure AI Search | Basic(복제 1·파티션 1) | 시간(켜 두면 계속) | 사용량과 무관하게 과금 |
| PostgreSQL Flexible | B1ms, 32GB | 시간 + 저장소 | |
| Azure OpenAI | chat GlobalStandard, embed Standard | 토큰 | quick_set 20문항 × 수 회 수준 |
| ACR | Basic | 일 | |
| Log Analytics | 사용량 | GB | 30일 보존 |
| Key Vault·관리 ID·VNet·사설 DNS | — | 작업·영역 | 미미 |

정리: `teardown-azure.ps1 -ResourceGroup <RG>`(리소스 그룹 통째 + Key Vault·OpenAI 일시 삭제 purge), 2~3일 뒤 비용 분석에서 0 확인.

## 9. 이전 절차(런북)·되돌리기

| 단계 | 하는 일 | 명령 | 완료 조건 |
|---|---|---|---|
| M0 | 정적 검증(로컬) | `uv run pytest`(retrieval) · `pytest platform/azure/test_azure_platform.py` | 전부 PASS |
| M1 | IaC 미리 보기 | `deploy-azure.ps1 -ResourceGroup <RG> -WhatIf`(0~2단계, 비용 없음) | what-if 에 삭제·교체 없음. 증적(P7_배포/evidence)이 생겨도 M2 는 막히지 않음(미커밋 검사는 app/ 만) |
| M2 | 과금 안전·리소스 생성 | `deploy-azure.ps1 -ResourceGroup <RG>` 0~3단계(0 = 지출 한도 점검) | 배포 성공, PG 재시작 |
| M3 | 이미지 | 4단계(5 = AKS 자격) 로컬 `docker build`(BuildKit) → `docker push` × 6 | 태그 = git 짧은 SHA |
| M4 | DB 첫 설정 | 6단계(클러스터 안 임시 psql **Job**, 매니페스트를 파일로 적용 — 명령줄 JSON 따옴표 문제 없음, 관리자 토큰은 1시간짜리·끝나면 Secret 삭제) | 역할 4개·DB·AGE 확장·권한 |
| M4b | 검색 스키마 | 7단계 `az rest` 로 동의어 맵·인덱스 PUT(배포자 권한, api-version 2026-04-01) | 200/201 |
| M5 | 배포 | 8단계 렌더 → `kubectl apply -k generated` | 모든 Deployment Available |
| M6 | 색인 | 9단계 Job | ingest.log 의 건수 = 로컬과 같은 청크 수 |
| M7 | 스모크 | 10단계(`smoke_probe.py`, pass 확인) | live_check.json: healthz ok, 하이브리드 hit ≥ 1, 그래프 fact ≥ 1 |
| M8 | 품질 비교 | 2주차 `quick-eval.ps1 -Base http://<IP>` | 2주차 기준선 대비 Recall·성공률 표(W3-P8-01) |

GitHub Actions 로 자동화할 경우: Entra 앱(또는 사용자 할당 ID)에 **GitHub OIDC 페더레이션 자격**(subject `repo:<owner>/retail-chatbot:environment:azure`)을 두고 `azure/login`(client-id·tenant-id·subscription-id 만, 비밀 없음) → `docker build`(BuildKit) → `az acr login` + `docker push` → 렌더 → `kubelogin` → `kubectl apply -k`. 수동 실행(`workflow_dispatch`)만 허용해 의도치 않은 과금을 막는다.

**되돌리기:** 로컬 k3d 스택은 그대로 남아 있다(1·2주차 폴더 수정 없음). 앱은 같은 이미지에서 `SEARCH_BACKEND=elastic`·`GRAPH_BACKEND=neo4j` 로 원래 저장소를 쓴다. Azure 쪽 문제는 리소스 그룹 삭제로 원상 복구.

## 10. 검증 계획

| # | 검증 | 방법 | 상태 |
|---|---|---|---|
| V1 | 기존 동작 회귀 없음 | retrieval-service 기존 시험 79건 | PASS — retrieval-service 전체 112/112(RUN_TS 2611271820) |
| V2 | AI Search 어댑터: 요청 모양·필터·키·원자적 색인·split/native·degraded·503·토큰(운영 배선)·스키마 비관리·이스케이프·시간 예산 | `test_azure_search.py` 17건(가짜 REST 서버) | PASS 17/17 |
| V3 | AGE 실행기: 열 별칭·SQL 모양·agtype·KST 날짜·DDL·식별자/역할 이름 검사·소유자 GRANT·시간 상한 | `test_age.py` 단위 10건 | PASS 10/10 |
| V4 | AGE 실제 DB 동등성(G1·G2)·권한 구조·지연(G3) | `test_age.py` 실DB 5건 + 비superuser 1건 + `scripts/age_bench.py`(apache/age:release_PG17_1.7.0) | **PASS** 6/6, p95 ≤ 7.51ms |
| V5 | 인프라 정적 규칙(키·비밀번호 인증 끔, ID↔서비스 계정, 최소 권한, 서브넷 권한, 예산, AGE 설정을 덮어쓰지 않음) | `test_azure_platform.py` 14건(`kubectl kustomize` 실제 렌더 포함) | PASS 14/14 |
| V6 | Spring 의존성·전체 시험 | `gradlew test`(Testcontainers) | PASS catalog 68/68 · chat 61/61 |
| V7a | Bicep 컴파일 | `az bicep build`(Bicep 0.49.2) | **PASS**(경고 1 → 수정, 재빌드 경고 0) |
| V7b | 스크립트 구문 | PowerShell 5.1 파서 | **PASS** 오류 0 |
| V7d | 배포 미리 보기 | `deploy-azure.ps1 -WhatIf` | **미실행** — 기관 테넌트 로그인이 보안 기본값(530035)으로 차단 |
| V7c | 배포 부품 리허설(6단계 DB 첫 설정·10단계 스모크) | `verify-deploy-steps.ps1`(로컬 k3d, PS 5.1) | **PASS** 7/7 — 토큰 파일·Secret 잔존 0, ConfigMap = SQL 원문, Job 서버 검증, 한글 질의 왕복 |
| V8 | 클라우드 실측: 하이브리드·한국어 분석 Recall, AGE 지연, 워크로드 ID 토큰 | M6~M8 | **미실행** — 배포 후 |

## 11. 위험·미확정

| # | 내용 | 대응 |
|---|---|---|
| R1 | `ko.lucene` 이 nori mixed + 사용자 사전과 같은 토큰을 내지 않을 수 있음(단일 토큰 등록 14줄 대응 수단 없음) | 동의어 맵 12줄 + 벡터 보완, V8 에서 `ko.microsoft` 와 비교 |
| R2 | AGE 의 `OPTIONAL MATCH`·`collect(DISTINCT …)`·`label()`·별칭 `ORDER BY` 는 매뉴얼 절 목록에 명시되지 않음 | **해소**: AGE 1.7.0 실측에서 모두 동작(V4). Azure 는 1.7.1 — 같은 계열 |
| R3 | Azure 관리형 AGE 에서 비관리자 계정의 `create_graph` 권한 범위가 문서에 없음 | 로컬 비superuser 시험(V4b)으로 bootstrap 의 AGE-GRANTS 만으로 색인 역할이 그래프를 만듦을 확인. Azure 에서 실패하면 6단계 로그로 원인 확인 후 bootstrap 의 GRANT 를 보강(관리자가 남의 스키마를 바꾸는 방식은 쓰지 않음) |
| R4 | LiteLLM 문서가 워크로드 ID 를 직접 언급하지 않음(DefaultAzureCredential 동작에 기댐) | M7 스모크에서 embed 호출 성공으로 확인, 실패 시 `azure_ad_token` 을 사이드카로 갱신 |
| R5 | 모델(gpt-4.1-mini)·버전의 `koreacentral` 제공 여부 | 배포 전 `az cognitiveservices model list -l koreacentral` |
| R6 | Spring Dockerfile 의 BuildKit 전용 문법(`RUN --mount`) | **해소**: ACR 작업 대신 로컬 BuildKit 빌드 → 푸시(로컬 build-all.ps1 과 같은 빌드) |
| R7 | AI Search·Azure OpenAI·Key Vault 공개 엔드포인트 | 다음 단계: 사설 엔드포인트 3개 + 사설 DNS |
| R8 | AI Search 의 서버 측 RRF 상수·점수는 로컬 k=60 과 다를 수 있음 | split 모드로 로컬과 같은 계산 유지 가능, native 는 순위만 사용 |
| R9 | Azure 관리자가 AGE 확장 객체(ag_catalog 표)에 GRANT 를 줄 수 있다는 가정 — 로컬 시험은 superuser 가 확장을 만든 뒤 관리자 흉내 계정에 같은 권한을 넘겨 재현(완전히 같지는 않음) | V8 첫 배포 6단계 로그로 확인, 실패 시 Azure 지원 문서 절차로 |
| R10 | api-version·AGE 버전 근거 | **해소**: 공식 API 버전 목록의 최신 안정판 2026-04-01 로 고정, AGE PG17 = 1.7.1 표와 LOAD 금지 문장을 원문 인용(`evidence/W3-P3-01_공식문서확인.md` 1·8행, 문서 갱신일 포함) |

## 12. 확인한 공식 문서(2026-11-27)

| 주제 | 문서 |
|---|---|
| AI Search 한국어 분석기(`ko.lucene`·`ko.microsoft`), 사용자 지정 분석기 토크나이저 목록 | learn.microsoft.com/azure/search/index-add-language-analyzers · index-add-custom-analyzers |
| 동의어 맵(Solr 형식, 티어별 개수: Free 3·Basic 3·S1 5) | learn.microsoft.com/azure/search/search-synonyms · search-limits-quotas-capacity |
| 하이브리드 질의(`search` + `vectorQueries`, RRF), api-version 2026-04-01(공식 버전 목록의 최신 안정판) | learn.microsoft.com/azure/search/hybrid-search-how-to-query · search-service-api-versions |
| 벡터 필드·HNSW·cosine, 키 규칙 | learn.microsoft.com/azure/search/vector-search-how-to-create-index · learn.microsoft.com/rest/api/searchservice/naming-rules |
| AI Search RBAC 역할·키 인증 끄기 | learn.microsoft.com/azure/search/search-security-enable-roles · search-security-rbac |
| PostgreSQL AGE(지원 버전 PG13~19, PG17 = AGE 1.7.1, 설정 절차, LOAD 금지) | learn.microsoft.com/azure/postgresql/azure-ai/generative-ai-age-overview · extensions/concepts-extensions-versions |
| AGE openCypher 절·prepared statement 매개변수 | age.apache.org/age-manual/master/index.html · advanced/prepared_statements.html |
| PostgreSQL Entra 인증·관리 ID 역할(`pgaadauth_create_principal_with_oid`) | learn.microsoft.com/azure/postgresql/security/security-entra-configure · security-manage-entra-users |
| AKS 워크로드 ID(OIDC 발급자, SA 주석, 파드 레이블, subject 형식, 주입 환경 변수) | learn.microsoft.com/azure/aks/workload-identity-deploy-cluster · azure.github.io/azure-workload-identity/docs/quick-start.html |
| kubelet ID → ACR AcrPull | learn.microsoft.com/azure/aks/cluster-container-registry-integration |
| LiteLLM Azure Entra 토큰(`enable_azure_ad_token_refresh`) | docs.litellm.ai/docs/providers/azure |
| text-embedding-3-large `dimensions`(1~3072), `Cognitive Services OpenAI User` | learn.microsoft.com/azure/search/cognitive-search-skill-azure-openai-embedding |
| JDBC Entra 인증 플러그인 클래스(`AzurePostgresqlAuthenticationPlugin`) | Maven Central `com.azure:azure-identity-extensions:1.3.1` jar 목록으로 클래스 존재 확인 |
