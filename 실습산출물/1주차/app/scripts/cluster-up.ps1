# W1-P4-01 로컬 클러스터 기동(멱등) — k3d 클러스터 retail + data·ai 플랫폼
# 사용: 산출물 루트(실습산출물/1주차)에서  powershell -ExecutionPolicy Bypass -File app/scripts/cluster-up.ps1
# 여러 번 실행해도 같은 상태가 된다: 클러스터·이미지는 있으면 건너뛰고, Secret·ConfigMap·매니페스트는 apply 로 갱신한다.
# 비밀은 저장소 루트 .env 에서 읽어 K8s Secret 으로만 넘긴다(R-3). 이 스크립트는 값을 출력하지 않는다(키 이름만).
[CmdletBinding()]
param(
    [string]$Cluster = 'retail',
    [string]$K3sImage = 'rancher/k3s:v1.35.5-k3s1',   # k3d 5.9.0 기본 k3s 버전을 고정(R-1)
    [string]$EsImage = 'retail/es-nori:8.15.3',
    [int]$WaitSeconds = 600
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path          # 실습산출물/1주차
$Repo = (Resolve-Path (Join-Path $Root '..\..')).Path                  # 저장소 루트
$EnvFile = Join-Path $Repo '.env'
$Base = Join-Path $Root 'app\platform\k8s\base'

function Step($msg) { Write-Host "==> $msg" }
function Invoke-Native {
    # 네이티브 명령 실행 후 종료 코드 확인(PowerShell 5.1 은 실패해도 예외를 던지지 않음)
    param([scriptblock]$Cmd, [string]$What)
    & $Cmd
    if ($LASTEXITCODE -ne 0) { throw "$What 실패(exit $LASTEXITCODE)" }
}
function Apply-Stdin {
    # kubectl create ... --dry-run=client -o yaml | kubectl apply -f -  (멱등 생성·갱신, 본문은 화면에 출력하지 않음)
    param([string[]]$CreateArgs, [string]$What)
    $yaml = & kubectl @CreateArgs --dry-run=client -o yaml
    if ($LASTEXITCODE -ne 0) { throw "$What 생성 실패" }
    $yaml | kubectl apply -f - | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "$What apply 실패" }
    Write-Host "    $What 적용"
}

# 1. 도구 확인
Step '도구 확인'
foreach ($t in 'docker', 'k3d', 'kubectl') {
    if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { throw "$t 가 PATH 에 없습니다" }
}
Invoke-Native { docker info --format '{{.ServerVersion}}' | Out-Null } 'Docker 데몬 확인'

# 2. .env 필수 키(값은 읽기만 하고 출력하지 않는다)
Step '.env 필수 키 확인'
if (-not (Test-Path $EnvFile)) { throw ".env 가 없습니다: 저장소 루트에 .env.example 을 복사해 값을 채우세요" }
$required = 'OLLAMA_BASE_URL', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'NEO4J_PASSWORD', 'LITELLM_MASTER_KEY'
$set = @{}
foreach ($line in Get-Content -Encoding UTF8 $EnvFile) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') { $set[$Matches[1]] = ($Matches[2].Trim().Length -gt 0) }
}
$missing = @($required | Where-Object { -not $set[$_] })
if ($missing.Count) { throw ".env 에 값이 비었거나 없는 키: $($missing -join ', ')" }
Write-Host "    필수 키 $($required.Count)개 값 있음"

# 3. 클러스터(있으면 건너뜀)
Step "k3d 클러스터 $Cluster"
$exists = @(k3d cluster list -o json | ConvertFrom-Json | Where-Object { $_.name -eq $Cluster }).Count -gt 0
if ($exists) {
    Write-Host '    이미 있음 — 시작만 확인'
    Invoke-Native { k3d cluster start $Cluster | Out-Null } '클러스터 시작'
} else {
    Invoke-Native { k3d cluster create $Cluster --image $K3sImage --agents 1 -p '8080:80@loadbalancer' --wait } '클러스터 생성'
}
Invoke-Native { kubectl config use-context "k3d-$Cluster" | Out-Null } 'kubectl 컨텍스트'

# 4. ES 커스텀 이미지(analysis-nori) 빌드·반입
Step "ES 이미지 $EsImage"
cmd /c "docker image inspect $EsImage >nul 2>&1"     # PS 5.1: 네이티브 stderr 를 PowerShell 로 받으면 Stop 모드에서 예외가 나므로 cmd 로 버림
if ($LASTEXITCODE -ne 0) {
    Invoke-Native { docker build -t $EsImage (Join-Path $Root 'app\platform\data\es') } 'ES 이미지 빌드'
} else { Write-Host '    로컬 이미지 있음 — 빌드 건너뜀' }
Invoke-Native { k3d image import $EsImage -c $Cluster | Out-Null } 'ES 이미지 반입'

# 5. 네임스페이스 → Secret(.env) → ConfigMap(LiteLLM) → 매니페스트
Step '네임스페이스·Secret·ConfigMap'
Invoke-Native { kubectl apply -f (Join-Path $Base 'namespaces.yaml') | Out-Null } '네임스페이스'
foreach ($ns in 'app', 'data', 'ai') {
    Apply-Stdin @('create', 'secret', 'generic', 'retail-secrets', "--from-env-file=$EnvFile", '-n', $ns) "Secret retail-secrets ($ns)"
}
Apply-Stdin @('create', 'configmap', 'litellm-config', "--from-file=config.yaml=$(Join-Path $Root 'app\platform\litellm\config.yaml')", '-n', 'ai') 'ConfigMap litellm-config (ai)'

Step '플랫폼 매니페스트 적용(data·ai)'
# base kustomization 에는 앱 6종·Ingress·시드 Job 도 들어 있다(W1-P7-01). 앱 이미지는 build-all.ps1 이후에 생기므로
# 여기서는 플랫폼 파일만 적용하고, 앱 배포는 kubectl apply -k app/platform/k8s/overlays/local 로 한다.
foreach ($f in 'postgres.yaml', 'elasticsearch.yaml', 'qdrant.yaml', 'neo4j.yaml', 'litellm.yaml') {
    Invoke-Native { kubectl apply -f (Join-Path $Base $f) } "kubectl apply $f"
}
# ConfigMap 이 바뀌어도 Deployment 는 자동 재시작하지 않으므로 재시작해 반영
Invoke-Native { kubectl -n ai rollout restart deployment/ai-gateway | Out-Null } 'ai-gateway 재시작'

# 6. 준비 대기
Step "준비 대기(최대 ${WaitSeconds}s)"
foreach ($w in @(
        @{ ns = 'data'; kind = 'statefulset'; name = 'postgres' },
        @{ ns = 'data'; kind = 'statefulset'; name = 'elasticsearch' },
        @{ ns = 'data'; kind = 'statefulset'; name = 'qdrant' },
        @{ ns = 'data'; kind = 'statefulset'; name = 'neo4j' },
        @{ ns = 'ai'; kind = 'deployment'; name = 'ai-gateway' })) {
    Invoke-Native { kubectl -n $w.ns rollout status "$($w.kind)/$($w.name)" --timeout="${WaitSeconds}s" } "$($w.name) 준비"
}
Invoke-Native { kubectl wait --for=condition=Ready pod --all -n data --timeout="${WaitSeconds}s" } 'data 파드 Ready'
Invoke-Native { kubectl wait --for=condition=Ready pod --all -n ai --timeout="${WaitSeconds}s" } 'ai 파드 Ready'
kubectl get pods -n data -o wide
kubectl get pods -n ai -o wide
Step '완료 — 다음: app/scripts/apply-schemas.ps1'
