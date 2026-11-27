# ADR-008 컴퓨트 = AKS(Container Apps 아님)

| 항목 | 내용 |
|---|---|
| 문서 ID | ADR-008 (W3-P3-01) |
| 주차·단계 | 3주차 · P3 설계 |
| 작성일 | 2026-11-27 |
| 입력(근거) | `W3-P3-01` §3.1, 1주차 아키텍처 §1(k3d), 강의 1주차 1차시(VM·App Service·Container Apps·AKS 비교) |
| 상태 | 검증(qc-chief R4 까지 반영 — 클라우드 실측 전) |

## 맥락
1·2주차는 k3d(k3s) 위 kustomize 매니페스트(앱 6 + LiteLLM + 데이터 4)로 돈다. 데이터 계층은 관리형으로 옮기므로(ADR-005·007) 남는 것은 상태 없는 앱 6개 + LiteLLM 이다.

## 결정
AKS(Free 티어 컨트롤 플레인 — 실습 등급, SLA 없음, 노드 2 × D2as_v5, AzureLinux, Azure CNI 오버레이, OIDC 발급자 + 워크로드 ID, 앱 라우팅, Key Vault CSI, Container Insights). 로컬 매니페스트를 base 로 두고 오버레이(`overlays/azure`)만 추가한다.

## 근거
결정적 근거는 **기존 kustomize 매니페스트 재사용(앱 매니페스트 수정 0)** 과 GPU 노드풀 확장 여지다. 워크로드 ID 는 Container Apps 의 앱 단위 관리 ID 로도 같은 최소 권한을 얻을 수 있으므로 근거로 삼지 않는다.

| 기준 | AKS | Container Apps |
|---|---|---|
| 기존 매니페스트 재사용 | kustomize 오버레이로 그대로 | 앱별 정의 새로 작성 |
| ID | 서비스 계정 단위 워크로드 ID | 앱 단위 관리 ID — **최소 권한 효과는 같다**(ID 방식은 결정 근거가 아님, R1 정정) |
| 운영 부담 | 노드 업그레이드(자동 채널 patch·NodeImage) | 거의 없음 |
| 비용 | 노드 VM 상시 | 사용량(0까지 축소 가능) |
| 확장 여지 | GPU 노드풀(자체 모델) | 서버리스 GPU(제약) |

## 결과
- 감수: 노드 VM 이 켜져 있는 동안 과금 → 실습 뒤 즉시 정리(`teardown-azure.ps1`).
- 재검토 조건: 상시 운영(트래픽 적음)으로 바뀌면 Container Apps 로 비용 비교.
