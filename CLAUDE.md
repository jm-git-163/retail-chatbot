# CLAUDE.md — retail-chatbot 작업 규칙

리테일·홍보 챗봇 MSA 실습 저장소. 모든 프롬프트(`W{주차}-P{단계}-{순번}`)는 아래 규칙을 따른다. 규칙을 인용할 때는 ID(`R-n`)로 부른다.

## 서비스 구성

| 서비스 | 스택 | 폴더 |
|---|---|---|
| web | Vue3 + nginx | `app/services/web` |
| api-gateway | Spring Cloud Gateway | `app/services/api-gateway` |
| chat-service | Spring Boot + Spring AI | `app/services/chat-service` |
| catalog-service | Spring Boot + JPA | `app/services/catalog-service` |
| agent-orchestrator | Python FastAPI + LangGraph | `app/services/agent-orchestrator` |
| retrieval-service | Python FastAPI (Hybrid·Graph RAG) | `app/services/retrieval-service` |

플랫폼: k3d(로컬 Kubernetes) · Traefik Ingress `http://localhost:8080` · PostgreSQL · Elasticsearch · Qdrant · Neo4j · ai-gateway(LiteLLM) → 호스트 Ollama.
경로는 모두 `실습산출물/{N}주차/` 기준이다.

## 규칙

- **R-1 버전 고정** — 스택·버전은 `실습산출물/0주차/versions.lock.md` 와 각 빌드 파일(`build.gradle`·`package.json`·`pyproject.toml`·이미지 태그)에 고정한다. `latest` 태그와 범위 버전(`^`, `~`, `>=`)은 쓰지 않는다.
- **R-2 로컬 전용·비용 0** — 모든 구성요소는 로컬 PC(Docker Desktop + k3d + 호스트 Ollama)에서 돈다. 클라우드 LLM은 선택 사항이고, AI Gateway 별칭으로만 추가한다.
- **R-3 비밀 관리** — 비밀은 `.env`(git 제외) → K8s Secret 으로만 전달한다. 코드·로그·커밋·채팅에 비밀 값을 출력하지 않는다. 예시는 `.env.example` 에 키 이름만 둔다.
- **R-4 공식 문서 확인** — 라이브러리 API·설정 키는 공식 문서로 확인한 뒤 사용한다. 확인하지 못한 것은 코드에 `// 확인 필요:` (Python은 `# 확인 필요:`) 주석을 단다.
- **R-5 산출물 위치** — 문서 산출물은 `실습산출물/{N}주차/` 의 단계 폴더(`P1_기획`~`P8_검증`)에 `{프롬프트ID}_{설명}.{확장자}` 로 만든다. 코드·설정·데이터는 `실습산출물/{N}주차/app/`, 실행마다 생기는 결과는 `<YYMMDDhhmm>` 폴더(실행 시작 때 한 번 정한 RUN_TS)에 둔다.
  저장소 루트 예외: `CLAUDE.md` · `README.md` · `.env*` · `.gitignore` · `.editorconfig` · `.github/` · `.claude/`.
- **R-6 테스트 = 완료** — 테스트가 통과하지 않으면 '완료'가 아니다. 실행하지 않은 검증은 PASS로 적지 않는다.
- **R-7 실패 처리** — 실패하면 원인 → 수정 → 재검증을 최대 3회 반복한다. 3회째도 실패하면 멈추고 원인·시도 내역·남은 선택지를 보고한다.
- **R-8 커밋 메시지** — Conventional Commits 를 쓰고 scope 는 프롬프트 ID(소문자)다. 예: `feat(w1-p4-03): retrieval-service 하이브리드 검색`, `docs(w1-p2-02): 요구사항명세서 생성`.
- **R-9 서비스 폴더 격리** — 한 작업(서브에이전트)은 자기 서비스 폴더만 수정한다. 다른 서비스 폴더를 수정하지 않는다(병렬 서브에이전트 충돌 방지). 공통 변경(`app/platform`, API 계약)은 오케스트레이터가 따로 한다.
- **R-10 검증 기록** — 프롬프트마다 검증 결과를 `{단계폴더}/{ID}_검증.md` 에 남기고(실행 명령 → 결과 표 → 실패·재시도 기록) `00_산출물목록.md` 에 행을 추가·갱신한다.
- **R-11 문서 머리말** — Markdown 산출물은 머리말 표(문서 ID · 주차·단계 · 작성일 · 입력(근거) · 상태(초안/검증/확정))로 시작한다.

## 주차 경계

- 지난 주 폴더는 수정하지 않는다. 다음 주는 지난 주 `app/` 을 복사해 이어 간다.
- 1주차는 '동작하는 시스템'(소량 시드 데이터), 2주차는 '믿을 수 있는 품질'(데이터·평가·최적화)이다.
