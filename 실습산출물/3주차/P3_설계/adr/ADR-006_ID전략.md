# ADR-006 ID 전략 = 방향별 관리 ID·워크로드 ID, 키 인증 끔

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-006 (W3-P3-01) |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 |
| 입력(근거) | `W3-P3-01` §6, 1주차 R-3(비밀 관리), 공식 문서(AKS 워크로드 ID·PostgreSQL Entra·AI Search RBAC) |
| 상태 | 검증(qc-chief R4 까지 반영 — 클라우드 실측 전) |

## 맥락
로컬 비밀은 `.env` → K8s Secret 4종(POSTGRES·NEO4J 비밀번호, LiteLLM 키, Ollama 주소)이고 모든 서비스가 같은 DB 계정을 쓴다. Azure 에서는 비밀을 없애고 서비스마다 권한을 나눠야 한다.

## 결정
| 방향 | 방식 |
|---|---|
| 파드 → Azure 데이터 서비스(AI Search·PostgreSQL·Azure OpenAI·Key Vault) | **워크로드 ID** — 서비스 계정 1개 ↔ 사용자 할당 ID 1개 + 페더레이션 자격(subject `system:serviceaccount:<ns>:<sa>`) |
| 노드 → ACR | **kubelet 관리 ID**(AcrPull) |
| AKS 컨트롤 플레인 | **사용자 할당** 관리 ID(`id-retail-aks-cp`) — 사용자 지정 서브넷의 Network Contributor 를 클러스터 생성 전에 주려고(설계서 §6.1) |
| AI Search 자체 | 시스템 할당 관리 ID |
| CI → Azure | 워크로드 ID 페더레이션(GitHub OIDC) |
| 사람 → Azure | Entra + Azure RBAC(AKS 로컬 계정 끔, PostgreSQL Entra 관리자) |
- 키·비밀번호 인증은 모두 끈다: AI Search·Azure OpenAI `disableLocalAuth`, PostgreSQL `passwordAuth: Disabled`, ACR 관리자 계정 끔.
- 질의 파드(읽기)와 색인 Job(데이터 쓰기)은 서로 다른 ID 로 나누고, 검색 스키마·DB 확장 같은 '설정' 권한은 파드에 주지 않는다(배포자만).
- DB 권한은 관리자가 superuser 가 아니라는 전제로: 관리자는 역할·DB·확장·자기 소유 객체 GRANT 만, 스키마는 각 서비스가 만들어 소유, 그래프 읽기 권한은 소유자(색인 Job)가 부여.
- 남는 비밀(LiteLLM 내부 키 1개)은 Key Vault → CSI(워크로드 ID) → Secret 동기화.

## 근거
1. 노드 관리 ID 를 파드가 공유하면 같은 노드의 모든 파드가 같은 권한을 가진다(폭발 반경 = 노드). 워크로드 ID 는 서비스 계정 단위라 최소 권한이 된다.
2. 이미지 pull 은 kubelet 이 하므로 파드 ID 가 아니라 kubelet 관리 ID 가 맞다.
3. 앱 코드 변경 최소: Python 은 `azure-identity`, Spring 은 JDBC 인증 플러그인(코드 0줄), LiteLLM 은 설정 1줄.

## 기각한 대안
| 대안 | 기각 이유 |
|---|---|
| 연결 문자열·키를 Key Vault 에 넣고 읽기 | 비밀이 여전히 존재(회전·유출 위험) |
| 노드(kubelet) ID 하나로 모든 서비스 | 최소 권한 위반 |
| AAD 파드 ID(구 방식) | 지원 종료, 워크로드 ID 로 대체됨 |
| 서비스 주체 + 클라이언트 비밀 | 비밀 회전 부담 |

## 결과
- 비밀 4개 → 1개, DB 계정 1개 → 서비스별 4개.
- 감수: 첫 배포 때 DB 역할 생성(`pgaadauth_create_principal_with_oid`)은 Bicep 으로 못 해서 관리자가 SQL 1회(`postgres-bootstrap.sql`). PostgreSQL 이 사설이라 클러스터 안 임시 파드에서 실행.
