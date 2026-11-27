# 3주차 버전 고정(R-1) — 2주차 app 위에 새로 더한 것

| 항목 | 내용 |
|---|---|
| 문서 ID | versions.lock(3주차) |
| 주차·단계 | 3주차 · 전체 |
| 작성일 | 2026-11-27 |
| 입력(근거) | 빌드 파일·이미지 태그·API 버전 |
| 상태 | 검증 |

실습산출물/0주차/versions.lock.md 는 이 저장소에 없다(0주차 폴더 미커밋). 3주차에서 새로 고정한 것만 적는다. 범위 버전·latest 없음.

| 구분 | 이름 | 고정 값 | 파일 |
|---|---|---|---|
| Python | azure-identity | 1.27.0 | app/services/retrieval-service/pyproject.toml·uv.lock |
| Python | psycopg[binary] | 3.3.9 | 같음 |
| Java(런타임) | com.azure:azure-identity-extensions | 1.3.1 | app/services/{chat,catalog}-service/build.gradle |
| 이미지(시험) | apache/age | release_PG17_1.7.0 (PostgreSQL 17.11, AGE 1.7.0) | tests/test_age.py |
| 이미지(배포 작업) | postgres(psql) | 17.2-alpine | deploy-azure.ps1 6단계 |
| 이미지(게이트웨이) | ghcr.io/berriai/litellm | v1.108.8(2주차와 같음) | base litellm.yaml |
| API | Azure AI Search REST | 2026-04-01(공식 API 버전 목록의 최신 안정판, P3_설계/evidence 1행) | config.py·deploy-azure.ps1 |
| API | Azure OpenAI(LiteLLM) | 2024-10-21 | litellm-azure.yaml |
| Azure | PostgreSQL Flexible Server | 17 | main.bicep |
| Azure | AKS | 배포 시점 지역 기본 버전(az aks get-versions) — 실행 기록에 남김 | deploy-azure.ps1 |
| Bicep API | managedClusters 2024-09-01 · flexibleServers 2024-08-01 · searchServices 2024-06-01-preview · CognitiveServices 2024-10-01 · Consumption/budgets 2023-11-01 | — | main.bicep |
