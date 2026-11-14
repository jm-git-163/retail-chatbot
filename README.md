# retail-chatbot — 로컬 k3d 리테일·홍보 챗봇

온·오프라인 패션·리빙 리테일 기업(가상)의 **고객 상담**(상품 추천·프로모션·정책 FAQ)과 **마케팅 홍보 문구 생성**을 돕는 챗봇 MVP입니다. 로컬 PC의 Docker Desktop + k3d 위에서 MSA로 동작하며, 비용 0원(로컬 LLM)과 합성 데이터만 사용합니다.

## 목표

| 시나리오 | 사용자 | 내용 |
|---|---|---|
| S1 상품 추천 | 고객 | 조건에 맞는 상품 추천("여름 출근용 린넨 셔츠 5만 원 이하") |
| S2 프로모션 안내 | 고객 | 상품에 적용되는 진행 중 프로모션·쿠폰 안내 |
| S3 정책 FAQ | 고객 | 배송·교환·반품 정책 안내 |
| S4 홍보 문구 생성 | 마케팅 담당자 | 채널·톤에 맞춘 인스타그램·배너 문구 |

모든 답변은 근거(문서·상품·프로모션 ID)를 함께 보여 줍니다. 상세는 `실습산출물/1주차/P1_기획/W1-P1-01_서비스정의.md`.

## 주차별 산출물 폴더

```
retail-chatbot/
├── CLAUDE.md · README.md · .editorconfig · .gitignore · .env.example   ← 저장소 루트 예외
└── 실습산출물/
    ├── 0주차/   환경 점검 리포트 · versions.lock.md · scripts/
    ├── 1주차/   '동작하는 시스템' — 00_산출물목록.md · P1_기획 … P8_검증 · app/
    └── 2주차/   '믿을 수 있는 품질' — 00_산출물목록.md · P1_기획 … P8_검증 · app/(1주차 app 복사)
```

| 폴더 | 내용 |
|---|---|
| `P1_기획` | 업무 조사·서비스 정의·저장소/하네스 |
| `P2_분석` | 요구사항 정본(EARS)·요구사항명세서.xlsx |
| `P3_설계` | 아키텍처·`api/`(OpenAPI)·`adr/`·데이터·`screens/`·화면설계서·에이전트 그래프 |
| `P4_개발` | 개발 단계 검증 기록(코드는 `app/`) |
| `P5_테스트` | 테스트 시나리오·`results/<YYMMDDhhmm>/` |
| `P6_빌드` · `P7_배포` | 이미지 빌드·k3d 배포 검증 기록 |
| `P8_검증` | `e2e/<YYMMDDhhmm>/` 캡처·테스트 결과 보고서 |
| `app/` | `services/`(6개) · `platform/`(k8s·litellm·data) · `data/seed` · `tests/` · `tools/` · `scripts/` |

산출물 색인은 각 주차의 `00_산출물목록.md`, 작업 규칙은 [CLAUDE.md](CLAUDE.md)(R-1~R-11)입니다.

## 실행 순서

1. 0주차 환경 점검: `실습산출물/0주차/scripts/doctor.ps1 -Full` 이 FAIL 0 이어야 합니다.
2. 이 폴더에서 Claude Code 실행: `claude -n "w1"`.
3. `실습자료/1주차_실습_프롬프트.md` 의 프롬프트를 **ID 순서대로**(W1-P1-01 → … → W1-P8-03) 붙여 넣습니다. `모드: plan` 프롬프트는 Shift+Tab 으로 plan 모드에서 실행합니다.
4. 각 프롬프트의 검증이 통과해야(`{단계폴더}/{ID}_검증.md` PASS) 다음 ID로 넘어갑니다.
5. 배포 후 접속: 웹 `http://localhost:8080` · API `http://localhost:8080/api`.
6. 2주차는 `1주차/app/` 을 `2주차/app/` 으로 복사해 이어 갑니다.

## 실행 방법

로컬 k3d 에 전체 스택을 올리는 명령이다. 각 명령의 매개변수·경로는 `실습산출물/1주차/app/scripts/*.ps1` 원문에서 확인했다(W1-P8-03). 1주차 기준 아직 한 번도 끝까지 실행하지 않았다 — 진행 상태는 `실습산출물/1주차/1주차_실습요약.md` §8.

**전제:** Docker Desktop 실행 중 · `docker`·`k3d`·`kubectl` 이 PATH 에 있음(cluster-up 1단계가 확인) · 호스트 Ollama 에 LiteLLM 설정(`app/platform/litellm/config.yaml`)이 부르는 모델(qwen2.5:3b·bge-m3)이 있음.

```powershell
# 0) .env 준비 — 저장소 루트에서. .env 가 없으면 .env.example 을 복사하고, 비어 있는 POSTGRES_PASSWORD·NEO4J_PASSWORD·LITELLM_MASTER_KEY 만
#    무작위 값으로 채운다(이미 값이 있으면 그대로, 값은 화면에 출력하지 않음). 직접 입력해도 된다.
powershell -ExecutionPolicy Bypass -File 실습산출물/1주차/app/scripts/init-env-secrets.ps1

# 이후 명령은 산출물 루트에서 실행한다
cd 실습산출물/1주차

# 1) 클러스터 기동(멱등): k3d 클러스터 retail(rancher/k3s:v1.35.5-k3s1, 에이전트 1, 8080:80@loadbalancer)
#    → ES nori 이미지 빌드·반입 → 네임스페이스 app·data·ai → Secret retail-secrets(.env)·ConfigMap litellm-config
#    → postgres·elasticsearch·qdrant·neo4j·ai-gateway 적용 후 Ready 대기(기본 600초, -WaitSeconds 로 변경)
powershell -ExecutionPolicy Bypass -File app/scripts/cluster-up.ps1

# 2) 검색 인덱스·그래프 스키마(멱등): ES kb-v1(+별칭 kb) · Qdrant kb_v1(+별칭 kb) · Neo4j 제약·인덱스
#    port-forward 로컬 포트 기본 19200·16333(-EsPort·-QdrantPort). PostgreSQL 스키마는 각 서비스 Flyway 가 만든다
powershell -ExecutionPolicy Bypass -File app/scripts/apply-schemas.ps1

# 3) 이미지 6개 빌드 → k3d image import. 태그 retail/<서비스>:<git 짧은 SHA> 와 :0.1.0(-Version)
#    -Scan 을 붙이면 aquasec/trivy:0.76.2 로 CRITICAL 스캔, -NoImport 면 반입 생략. 결과표는 P6_빌드/evidence 에 생긴다
powershell -ExecutionPolicy Bypass -File app/scripts/build-all.ps1

# 4) 배포: 플랫폼 + 앱 6종 + Ingress + 시드 Job(seed-ingest), 이미지 태그 0.1.0 고정
kubectl apply -k app/platform/k8s/overlays/local
kubectl -n app wait --for=condition=Available deployment --all --timeout=600s

# 5) 시드 색인 Job 확인(retrieval-service /healthz 를 최대 5분 기다린 뒤 POST /ingest/seed 1회)
kubectl -n app wait --for=condition=complete job/seed-ingest --timeout=900s
kubectl -n app logs job/seed-ingest
#    다시 돌리려면: kubectl -n app delete job seed-ingest  후  kubectl apply -k app/platform/k8s/overlays/local

# 6) 접속 정보·응답 코드(웹 http://localhost:8080 · API http://localhost:8080/api · port-forward 안내). 기준 주소는 -Base
#    출력은 실행마다 RUN_TS 를 붙여 UTF-8 로 남긴다(R-5)
$ts = Get-Date -Format 'yyMMddHHmm'; New-Item -ItemType Directory -Force P7_배포/evidence | Out-Null
powershell -ExecutionPolicy Bypass -File app/scripts/urls.ps1 | Out-File -Encoding utf8 "P7_배포/evidence/W1-P7-01_urls_$ts.txt"
```

**테스트**

```powershell
# 단위(Gradle 3 · pytest 2 · Vitest 1) → port-forward → 통합(app/tests/integration) → P5_테스트/results/<RUN_TS>/
powershell -ExecutionPolicy Bypass -File app/scripts/test-all.ps1                     # -SkipUnit / -SkipIntegration / -JavaHome <JDK21>
# E2E(Playwright, app/tests/e2e) → P8_검증/e2e/<RUN_TS>/ 캡처·JUnit·HTML 보고서
powershell -ExecutionPolicy Bypass -File app/scripts/e2e.ps1                          # -BaseUrl(기본 http://localhost:8080) · -Grep TS-S1-01
#    TS-CM-27 은 기본(-FaultMode kubectl)으로 ai-gateway 레플리카를 0 → 1 로 바꿔 장애를 주입한다. 주입하지 않으려면 -FaultMode none
# 산출물 정합성(경로·파일 이름·FR 수, urls.ps1 출력에 http://localhost:8080 이 있는지)
python app/tools/check_deliverables.py --urls-output "P7_배포/evidence/W1-P7-01_urls_$ts.txt"
```

**JDK 21:** Spring 서비스 3종은 Java 21 toolchain 이다. 이 PC 의 시스템 java 는 17 이라 Temurin 21.0.13 을 `C:\Users\user\dev-tools\jdk-21.0.13+9` 에 따로 두고 `JAVA_HOME` 만 지정한다(시스템 설정은 그대로). test-all.ps1 은 이 경로가 `-JavaHome` 기본값이고, gradlew 를 직접 돌릴 때는 `$env:JAVA_HOME = 'C:\Users\user\dev-tools\jdk-21.0.13+9'` 를 먼저 둔다. 다른 PC 는 자기 JDK 21 경로를 `-JavaHome` 으로 넘긴다. 이미지 빌드는 Dockerfile 의 temurin 21 이미지를 쓰므로 호스트 JDK 와 무관하다.

**Windows PowerShell 5.1 주의:**

- `.ps1` 은 UTF-8 **BOM** 으로 저장한다(`.editorconfig`). BOM 이 없으면 5.1 이 cp949 로 읽어 한글 줄에서 구문 오류가 난다.
- 네이티브 명령(`kubectl`·`docker`·`k3d`)이 실패해도 5.1 은 예외를 던지지 않는다. 스크립트는 `$LASTEXITCODE` 로 판정하고, 손으로 실행할 때도 `$LASTEXITCODE` 를 확인한다. 네이티브 명령에 `2>&1` 을 붙이면 stderr 가 오류 레코드로 바뀌어 성공해도 실패처럼 보인다.
- `&&`·`||` 가 없다. `A; if ($?) { B }` 로 잇는다.
- 5.1 의 `>`·`Out-File` 기본 인코딩은 UTF-16LE 다(프로필 설정에 따라 다를 수 있음). 다른 도구가 읽을 파일은 `-Encoding utf8` 을 명시한다.
- 실행 정책에 막히면 위처럼 `powershell -ExecutionPolicy Bypass -File …` 로 부른다.

## 비밀 관리

`.env.example` 을 `.env` 로 복사해 값을 채웁니다. `.env` 는 git 에서 제외되며, 클러스터에는 K8s Secret 으로만 전달합니다(CLAUDE.md R-3).
