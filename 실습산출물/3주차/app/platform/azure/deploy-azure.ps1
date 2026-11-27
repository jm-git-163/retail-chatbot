# W3-P7-01 Azure 배포 — 사람이 승인한 뒤 실행한다(비용 발생: 설계서 §8). 끝나면 teardown-azure.ps1 로 정리.
# 사용(산출물 루트 실습산출물/3주차 에서):
#   powershell -ExecutionPolicy Bypass -File app/platform/azure/deploy-azure.ps1 -ResourceGroup rg-retail-w3 -BudgetAmount 30 [-WhatIf]
# 전제: az(2.60+)·kubectl·kubelogin·docker 실행 중, az login 완료, 구독에 Owner(또는 Contributor + User Access Administrator).
# 단계: 0 과금 안전 점검(지출 한도) → 1 RG → 2 Bicep(what-if 먼저) → 3 PG 재시작(AGE 사전 로드) → 4 이미지(로컬 빌드 → ACR 푸시)
#       → 5 AKS 자격 → 6 DB 첫 설정 → 7 검색 스키마(배포자 권한) → 8 오버레이 적용 → 9 색인 Job → 10 스모크.
# 결과(비밀 없음)는 P7_배포/evidence/<RUN_TS>/ 에.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ResourceGroup,
    [string]$Location = 'koreacentral',
    [string]$Prefix = 'retail',
    [int]$BudgetAmount = 30,
    [switch]$WhatIf,
    [switch]$AllowNoSpendingLimit,
    [string[]]$Services = @('api-gateway', 'chat-service', 'catalog-service', 'agent-orchestrator', 'retrieval-service', 'web')
)
$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 의 기본 파이프 인코딩은 ASCII — 한글이 '?' 가 되지 않게 UTF-8 로(R1 차단 3)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = $utf8; [Console]::OutputEncoding = $utf8
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path   # 실습산출물/3주차
$App = Join-Path $Root 'app'
$Here = $PSScriptRoot
$RunTs = Get-Date -Format 'yyMMddHHmm'
$Ev = Join-Path $Root "P7_배포\evidence\$RunTs"
New-Item -ItemType Directory -Force $Ev | Out-Null
$Tmp = Join-Path $env:TEMP "retail-deploy-$RunTs"
New-Item -ItemType Directory -Force $Tmp | Out-Null
function Step($n, $msg) { Write-Host "[$n] $msg" -ForegroundColor Cyan; "[$n] $(Get-Date -Format s) $msg" | Out-File -Append -Encoding utf8 (Join-Path $Ev 'steps.log') }
. (Join-Path $PSScriptRoot 'deploy-lib.ps1')   # Native · Write-Utf8 · Invoke-PgBootstrap · Invoke-SmokeProbe

foreach ($t in 'az', 'kubectl', 'kubelogin', 'docker') { if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { throw "$t 가 PATH 에 없습니다" } }
$me = az ad signed-in-user show --query '{id:id, upn:userPrincipalName, mail:mail}' -o json | ConvertFrom-Json
if (-not $me.id) { throw 'az login 먼저' }
$sub = az account show --query '{id:id, name:name}' -o json | ConvertFrom-Json
$Tag = (git -C $Root rev-parse --short HEAD).Trim()
# 이미지 태그 = 빌드한 소스의 커밋. 검사 대상은 소스(app/)만 — 이 스크립트가 남기는 증적(P7_배포/evidence)은 제외(R3 N8)
if (git -C $Root status --porcelain -- app) { throw "app/ 에 커밋 안 된 변경이 있습니다 — 이미지 태그($Tag)가 실제 빌드 소스를 가리키도록 먼저 커밋하세요" }

Step 0 "과금 안전 점검 — 구독 '$($sub.name)' 의 지출 한도(크레딧 소진 시 자동 정지)"
$pol = az rest --method get --url "https://management.azure.com/subscriptions/$($sub.id)?api-version=2022-12-01" --query 'subscriptionPolicies' -o json | ConvertFrom-Json
$pol | ConvertTo-Json | Out-File -Encoding utf8 (Join-Path $Ev 'subscription_policies.json')
if ($pol.spendingLimit -ne 'On' -and -not $AllowNoSpendingLimit) {
    throw "지출 한도가 '$($pol.spendingLimit)' 입니다(크레딧을 넘으면 카드로 과금될 수 있음). 배포를 멈춥니다. 확인 후에만 -AllowNoSpendingLimit"
}
Write-Host "  spendingLimit=$($pol.spendingLimit) quotaId=$($pol.quotaId)"

Step 1 "리소스 그룹 $ResourceGroup ($Location)"
Native { az group create -n $ResourceGroup -l $Location --tags project=retail-chatbot week=w3 owner=$($me.upn) -o none }

Step 2 'Bicep 배포(먼저 what-if)'
$k8sVer = az aks get-versions -l $Location --query "values[?isDefault].version | [0]" -o tsv   # 지역 기본(지원) 버전
$mail = if ($me.mail) { $me.mail } else { $me.upn }
$bp = @('-g', $ResourceGroup, '-f', (Join-Path $Here 'main.bicep'), '-p', "prefix=$Prefix", "adminPrincipalId=$($me.id)",
        "adminPrincipalName=$($me.upn)", "kubernetesVersion=$k8sVer", "budgetAmount=$BudgetAmount", "budgetEmail=$mail")
Native { az deployment group what-if @bp --no-pretty-print -o json | Out-File -Encoding utf8 (Join-Path $Ev 'whatif.json') }
if ($WhatIf) { Write-Host "what-if 결과: $Ev\whatif.json (배포하지 않음)"; return }
Native { az deployment group create -n main @bp -o none }
$outFile = Join-Path $Ev 'outputs.json'   # 비밀 없음(이름·엔드포인트·클라이언트 ID)
Native { az deployment group show -g $ResourceGroup -n main --query properties.outputs -o json | Out-File -Encoding utf8 $outFile }
$o = Get-Content $outFile -Raw -Encoding UTF8 | ConvertFrom-Json

Step 3 'PostgreSQL: shared_preload_libraries 에 age 추가(기존 값 유지) → 재시작'
$pgn = $o.pgName.value
$cur = az postgres flexible-server parameter show -g $ResourceGroup -s $pgn -n shared_preload_libraries --query value -o tsv
$libs = @(($cur -split ',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($libs -notcontains 'age') { $libs += 'age' }
"before=$cur after=$($libs -join ',')" | Out-File -Encoding utf8 (Join-Path $Ev 'pg_preload.txt')
Native { az postgres flexible-server parameter set -g $ResourceGroup -s $pgn -n shared_preload_libraries --value ($libs -join ',') -o none }
Native { az postgres flexible-server restart -g $ResourceGroup -n $pgn -o none }

Step 4 "이미지: 로컬 docker 빌드(BuildKit) → ACR 푸시, 태그 $Tag"
$acr = $o.acrLoginServer.value
Native { az acr login -n $acr.Split('.')[0] }
foreach ($s in $Services) {
    $img = "$acr/retail/${s}:$Tag"
    $env:DOCKER_BUILDKIT = '1'
    Native { docker build -f (Join-Path $App "services\$s\Dockerfile") -t $img $App }
    Native { docker push $img }
}

Step 5 'AKS 자격 증명(Entra, 로컬 계정 꺼짐)'
Native { az aks get-credentials -g $ResourceGroup -n $o.aksName.value --overwrite-existing -o none }
Native { kubelogin convert-kubeconfig -l azurecli }

Step 6 'DB 첫 설정(역할·데이터베이스·AGE 확장·권한) — PostgreSQL 은 사설이라 클러스터 안 임시 Job 으로(deploy-lib.ps1)'
Invoke-PgBootstrap -Identities $o.identities.value -PgHost $o.pgHost.value -AdminUpn $me.upn `
    -SqlPath (Join-Path $Here 'postgres-bootstrap.sql') -TmpDir $Tmp -EvDir $Ev | Out-Null

Step 7 '검색 스키마(동의어 맵·인덱스) — 배포자 권한(Search Service Contributor)으로, 파드에는 주지 않음'
$api = '2026-04-01'   # 공식 API 버전 목록의 최신 안정판(P3_설계/evidence 1행)
$se = $o.searchEndpoint.value
$syn = Join-Path $App 'platform\data\aisearch-synonyms-kb.json'
Native { az rest --method put --url "$se/synonymmaps/kb-synonyms?api-version=$api" --resource 'https://search.azure.com' --headers 'Content-Type=application/json' --body "@$syn" -o none }
$idx = Join-Path $App 'platform\data\aisearch-index-kb.json'
Native { az rest --method put --url "$se/indexes/kb-v1?api-version=$api" --resource 'https://search.azure.com' --headers 'Content-Type=application/json' --body "@$idx" -o none }

Step 8 '오버레이 렌더·적용'
Native { python (Join-Path $Here 'render_overlay.py') --outputs $outFile --tag $Tag }
$gen = Join-Path $App 'platform\k8s\overlays\azure\generated'
kubectl -n app delete job retrieval-ingest --ignore-not-found | Out-Null   # Job 템플릿은 바꿀 수 없는 필드 → 지우고 다시
Native { kubectl apply -k $gen }
Native { kubectl -n ai rollout status deploy/ai-gateway --timeout=600s }
Native { kubectl -n app wait --for=condition=Available deployment --all --timeout=900s }

Step 9 '색인 Job(쓰기 역할 ID) — 그래프를 만들고 질의 ID 에 읽기 권한까지 준다'
kubectl -n app wait --for=condition=complete job/retrieval-ingest --timeout=1200s
$ok = $LASTEXITCODE -eq 0
kubectl -n app logs job/retrieval-ingest | Out-File -Encoding utf8 (Join-Path $Ev 'ingest.log')
if (-not $ok) { throw '색인 Job 실패 — ingest.log 확인' }

Step 10 '스모크(질의 파드 안에서 계약 3종, deploy-lib.ps1)'
$ip = kubectl -n app get ingress retail -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
"web=http://$ip/  api=http://$ip/api" | Out-File -Encoding utf8 (Join-Path $Ev 'urls.txt')
Invoke-SmokeProbe -ProbePath (Join-Path $Here 'smoke_probe.py') -OutFile (Join-Path $Ev 'live_check.json') | Out-Null
Write-Host "완료. 증적: $Ev  ·  접속: http://$ip/  ·  정리: teardown-azure.ps1 -ResourceGroup $ResourceGroup"
