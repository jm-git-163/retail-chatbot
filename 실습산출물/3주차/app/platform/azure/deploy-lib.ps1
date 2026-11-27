# W3-P7-01 배포 부품 — deploy-azure.ps1 이 점 소싱(. .\deploy-lib.ps1)해서 쓰고, verify-deploy-steps.ps1 이 로컬 k3d 에서 같은 함수를 시험한다.
# Windows PowerShell 5.1 기준: 경로는 변수에 먼저 담아 "--opt=$var" 한 덩어리로 넘긴다(괄호 식을 붙이면 인자 2개로 쪼개짐, R2 차단 1).

$script:Utf8 = New-Object System.Text.UTF8Encoding($false)
function Native { param([scriptblock]$b) & $b; if ($LASTEXITCODE -ne 0) { throw "명령 실패(exit $LASTEXITCODE): $b" } }
function Write-Utf8($path, $text) { [System.IO.File]::WriteAllText($path, $text, $script:Utf8) }

function New-PgBootstrapJob {
    <# psql Job 매니페스트(YAML 텍스트). 변수는 psql -v 인자 목록으로 — 명령줄 JSON 을 쓰지 않는다. #>
    param([Parameter(Mandatory)]$Identities, [Parameter(Mandatory)][string]$PgHost, [Parameter(Mandatory)][string]$AdminUpn)
    $vars = [ordered]@{}
    foreach ($k in 'catalog', 'chat', 'ingest', 'retrieval') {
        $vars["${k}_name"] = $Identities.$k.name; $vars["${k}_oid"] = $Identities.$k.principalId
    }
    foreach ($v in $vars.Values + $PgHost + $AdminUpn) { if ("$v" -match "['`"\r\n]") { throw "허용되지 않는 문자: $v" } }
    $argsYaml = ($vars.GetEnumerator() | ForEach-Object { "            - -v`n            - '$($_.Key)=$($_.Value)'" }) -join "`n"
    return @"
apiVersion: batch/v1
kind: Job
metadata: { name: pg-bootstrap, namespace: ops }
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 600
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: psql
          image: postgres:17.2-alpine
          envFrom: [{ secretRef: { name: pg-admin-token } }]
          env:
            - { name: PGHOST, value: '$PgHost' }
            - { name: PGUSER, value: '$AdminUpn' }
            - { name: PGDATABASE, value: postgres }
            - { name: PGSSLMODE, value: require }
          command: [psql]
          args:
$argsYaml
            - -f
            - /sql/bootstrap.sql
          volumeMounts: [{ name: sql, mountPath: /sql }]
      volumes: [{ name: sql, configMap: { name: pg-bootstrap-sql } }]
"@
}

function Invoke-PgBootstrap {
    <# DB 첫 설정. 관리자 토큰은 임시 파일 → --from-env-file(명령줄 인자에 안 실림). Secret·ConfigMap·Job 생성이 모두 try 안,
       finally 에서 토큰 파일과 Secret 을 지운다. -ServerDryRun 이면 Job 은 서버 검증만(--dry-run=server)하고 실행하지 않는다. #>
    param([Parameter(Mandatory)]$Identities, [Parameter(Mandatory)][string]$PgHost, [Parameter(Mandatory)][string]$AdminUpn,
          [Parameter(Mandatory)][string]$SqlPath, [Parameter(Mandatory)][string]$TmpDir, [Parameter(Mandatory)][string]$EvDir,
          [scriptblock]$GetToken = { az account get-access-token --resource-type oss-rdbms --query accessToken -o tsv },
          [switch]$ServerDryRun)
    $tokFile = Join-Path $TmpDir 'pg.env'
    $jobFile = Join-Path $TmpDir 'pg-bootstrap.yaml'
    Write-Utf8 $jobFile (New-PgBootstrapJob -Identities $Identities -PgHost $PgHost -AdminUpn $AdminUpn)
    try {
        Native { kubectl create namespace ops --dry-run=client -o yaml | kubectl apply -f - } | Out-Null
        kubectl -n ops delete job pg-bootstrap --ignore-not-found | Out-Null
        kubectl -n ops delete secret pg-admin-token --ignore-not-found | Out-Null
        $tok = & $GetToken
        if (-not $tok) { throw '관리자 토큰을 받지 못했습니다' }
        Write-Utf8 $tokFile "PGPASSWORD=$tok"; $tok = $null
        Native { kubectl -n ops create secret generic pg-admin-token "--from-env-file=$tokFile" -o name } | Out-Null
        Native { kubectl -n ops create configmap pg-bootstrap-sql "--from-file=bootstrap.sql=$SqlPath" --dry-run=client -o yaml | kubectl apply -f - } | Out-Null
        if ($ServerDryRun) {
            Native { kubectl apply --dry-run=server -f $jobFile -o name } | Out-Null
            return 'dry-run'
        }
        Native { kubectl apply -f $jobFile } | Out-Null
        $ok = $false
        foreach ($i in 1..60) {   # 최대 300초. 완료·실패 어느 쪽이든 바로 끝낸다(R3: 실패해도 300초 대기하던 문제)
            $st = kubectl -n ops get job pg-bootstrap -o jsonpath='{.status.succeeded}/{.status.failed}'
            if ($st -like '1/*') { $ok = $true; break }
            if ($st -match '/[1-9]') { break }
            Start-Sleep -Seconds 5
        }
        kubectl -n ops logs job/pg-bootstrap | Out-File -Encoding utf8 (Join-Path $EvDir 'pg_bootstrap.log')
        if (-not $ok) { throw 'pg-bootstrap 실패 — pg_bootstrap.log 확인' }
        return 'ok'
    } finally {
        Remove-Item $tokFile -Force -ErrorAction SilentlyContinue
        kubectl -n ops delete secret pg-admin-token --ignore-not-found | Out-Null
    }
}

function Invoke-SmokeProbe {
    <# 질의 파드 안에서 계약 3종. 프로브(ASCII)는 표준 입력으로 — kubectl cp 의 'C:' 경로 문제가 없다(R2 차단 2). 마지막 줄 pass 판정. #>
    param([Parameter(Mandatory)][string]$ProbePath, [Parameter(Mandatory)][string]$OutFile,
          [string]$Namespace = 'app', [string]$Target = 'deploy/retrieval-service')
    $probe = Get-Content -Raw -Encoding ASCII $ProbePath
    $res = $probe | kubectl -n $Namespace exec -i $Target -- python -
    if ($LASTEXITCODE -ne 0) { throw "프로브 실행 실패(exit $LASTEXITCODE)" }
    $res | Out-File -Encoding utf8 $OutFile
    $last = ($res | Select-Object -Last 1) | ConvertFrom-Json
    if (-not $last.pass) { throw "스모크 실패 — $OutFile 확인" }
    return $last
}
