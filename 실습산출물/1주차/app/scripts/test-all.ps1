# W1-P5-02 전체 테스트 실행 — 단위(Gradle 3 · pytest 2 · Vitest 1) → port-forward → 통합(pytest: 비파괴 → 장애 주입) → 정리
# 사용: 산출물 루트(실습산출물/1주차)에서  powershell -ExecutionPolicy Bypass -File app/scripts/test-all.ps1 [-SkipUnit] [-SkipIntegration] [-SkipDisruptive]
# 통합 2단계(-m disruptive)는 kubectl scale·rollout·set env 로 장애를 넣고 테스트 finally 에서 원복한다(데이터 삭제 없음). W1-P7-01 측정(-m p7)은 여기서 돌리지 않는다.
# 결과: P5_테스트/results/<RUN_TS>/{unit,integration}/*.xml (JUnit XML) + summary.md
# 비밀: 통합 테스트용 자격 증명은 클러스터 Secret retail-secrets 에서 읽어 자식 프로세스 환경 변수로만 넘긴다(출력하지 않음, R-3).
[CmdletBinding()]
param(
    [switch]$SkipUnit,
    [switch]$SkipIntegration,
    [switch]$SkipDisruptive,
    [string]$JavaHome = 'C:\Users\user\dev-tools\jdk-21.0.13+9'
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$RunTs = Get-Date -Format 'yyMMddHHmm'                                 # 실행 시작 때 한 번만 정한다(R-5)
$Out = Join-Path $Root "P5_테스트\results\$RunTs"
$UnitDir = Join-Path $Out 'unit'; $IntDir = Join-Path $Out 'integration'
New-Item -ItemType Directory -Force $UnitDir, $IntDir | Out-Null
$Svc = Join-Path $Root 'app\services'
$rows = New-Object System.Collections.Generic.List[object]
Write-Host "RUN_TS=$RunTs  결과: $Out"

function Run-Step {
    # 명령을 실행하고 걸린 시간·종료 코드를 남긴다. 실패해도 다음 단계로 진행(전체 결과를 모으기 위해).
    param([string]$Layer, [string]$Name, [scriptblock]$Cmd, [string]$Log)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $Cmd *>&1 | Out-File -Encoding utf8 $Log
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $sw.Stop()
    $rows.Add([pscustomobject]@{ Layer = $Layer; Name = $Name; Exit = $code; Seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1) })
    Write-Host ("  {0,-12} {1,-22} exit={2} {3}s" -f $Layer, $Name, $code, [math]::Round($sw.Elapsed.TotalSeconds, 1))
}

function Count-JUnit([string]$Dir, [string]$Prefix) {
    # JUnit XML 의 testcase 를 직접 센다(보고 숫자 = 파일 숫자)
    $t = 0; $f = 0; $s = 0
    foreach ($x in Get-ChildItem $Dir -Filter "$Prefix*.xml" -ErrorAction SilentlyContinue) {
        [xml]$doc = Get-Content -Raw -Encoding UTF8 $x.FullName
        foreach ($tc in $doc.SelectNodes('//testcase')) {
            $t++
            if ($tc.SelectSingleNode('failure|error')) { $f++ }
            elseif ($tc.SelectSingleNode('skipped')) { $s++ }
        }
    }
    return @{ total = $t; failed = $f; skipped = $s; passed = $t - $f - $s }
}

# ── 1. 단위 ─────────────────────────────────────────────
if (-not $SkipUnit) {
    Write-Host '==> 단위 테스트'
    $env:JAVA_HOME = $JavaHome
    foreach ($s in 'api-gateway', 'chat-service', 'catalog-service') {
        $dir = Join-Path $Svc $s
        Run-Step 'unit' $s { Push-Location $dir; try { & .\gradlew.bat --no-daemon clean test } finally { Pop-Location } } (Join-Path $UnitDir "$s.log")
        Get-ChildItem (Join-Path $dir 'build\test-results\test') -Filter '*.xml' -ErrorAction SilentlyContinue |
            ForEach-Object { Copy-Item $_.FullName (Join-Path $UnitDir "$s--$($_.Name)") }
    }
    foreach ($s in 'retrieval-service', 'agent-orchestrator') {
        $dir = Join-Path $Svc $s; $xml = Join-Path $UnitDir "$s--pytest.xml"
        Run-Step 'unit' $s { Push-Location $dir; try { & uv run pytest -q --junitxml=$xml } finally { Pop-Location } } (Join-Path $UnitDir "$s.log")
    }
    $xml = Join-Path $UnitDir 'web--vitest.xml'
    Run-Step 'unit' 'web' { Push-Location (Join-Path $Svc 'web'); try { & npx vitest run --reporter=default --reporter=junit --outputFile.junit=$xml } finally { Pop-Location } } (Join-Path $UnitDir 'web.log')
}

# ── 2. 통합(port-forward) ───────────────────────────────
if (-not $SkipIntegration) {
    Write-Host '==> 통합 테스트(port-forward)'
    $forwards = @(
        @{ ns = 'data'; svc = 'postgres'; local = 25432; remote = 5432 },
        @{ ns = 'data'; svc = 'elasticsearch'; local = 29200; remote = 9200 },
        @{ ns = 'data'; svc = 'qdrant'; local = 26333; remote = 6333 },
        @{ ns = 'data'; svc = 'neo4j'; local = 27687; remote = 7687 },
        @{ ns = 'ai'; svc = 'ai-gateway'; local = 24000; remote = 4000 },
        @{ ns = 'app'; svc = 'api-gateway'; local = 28080; remote = 8080 },
        @{ ns = 'app'; svc = 'chat-service'; local = 28081; remote = 8081 },
        @{ ns = 'app'; svc = 'catalog-service'; local = 28082; remote = 8082 },
        @{ ns = 'app'; svc = 'agent-orchestrator'; local = 28090; remote = 8090 },
        @{ ns = 'app'; svc = 'retrieval-service'; local = 28091; remote = 8091 })
    $procs = @()
    try {
        foreach ($f in $forwards) {
            $procs += Start-Process kubectl -ArgumentList @('-n', $f.ns, 'port-forward', "svc/$($f.svc)", "$($f.local):$($f.remote)") -PassThru -WindowStyle Hidden
        }
        foreach ($f in $forwards) {
            $ok = $false
            for ($i = 0; $i -lt 40 -and -not $ok; $i++) {
                try { $c = New-Object Net.Sockets.TcpClient('127.0.0.1', $f.local); $c.Close(); $ok = $true } catch { Start-Sleep -Milliseconds 500 }
            }
            if (-not $ok) { throw "port-forward $($f.svc) $($f.local) 준비 안 됨" }
        }
        # Secret → 자식 프로세스 환경 변수(값은 화면에 쓰지 않는다)
        function Get-SecretValue([string]$Key) {
            $b64 = kubectl -n data get secret retail-secrets -o "jsonpath={.data.$Key}"
            if ($LASTEXITCODE -ne 0 -or -not $b64) { throw "Secret 키 $Key 없음" }
            return [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
        }
        $env:IT_PG_DSN_HOST = '127.0.0.1'; $env:IT_PG_PORT = '25432'; $env:IT_PG_DB = 'retail'
        $env:IT_PG_USER = Get-SecretValue 'POSTGRES_USER'; $env:IT_PG_PASSWORD = Get-SecretValue 'POSTGRES_PASSWORD'
        $env:IT_ES_URL = 'http://127.0.0.1:29200'; $env:IT_QDRANT_URL = 'http://127.0.0.1:26333'
        $env:IT_NEO4J_URI = 'bolt://127.0.0.1:27687'; $env:IT_NEO4J_USER = 'neo4j'; $env:IT_NEO4J_PASSWORD = Get-SecretValue 'NEO4J_PASSWORD'
        $env:IT_AI_GATEWAY_URL = 'http://127.0.0.1:24000'; $env:IT_LITELLM_MASTER_KEY = (kubectl -n ai get secret retail-secrets -o 'jsonpath={.data.LITELLM_MASTER_KEY}' | ForEach-Object { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($_)) })
        $env:IT_API_GATEWAY_URL = 'http://127.0.0.1:28080'; $env:IT_CHAT_URL = 'http://127.0.0.1:28081'; $env:IT_CATALOG_URL = 'http://127.0.0.1:28082'
        $env:IT_ORCHESTRATOR_URL = 'http://127.0.0.1:28090'; $env:IT_RETRIEVAL_URL = 'http://127.0.0.1:28091'
        $env:IT_RUN_TS = $RunTs
        $env:PYTHONUTF8 = '1'                                              # 한글 출력이 로그에서 \uXXXX 로 바뀌지 않게
        $itDir = Join-Path $Root 'app\tests\integration'
        # 1단계: 비파괴 통합(pyproject addopts 기본 = not disruptive and not p7)
        $xml = Join-Path $IntDir 'integration--pytest.xml'
        Run-Step 'integration' 'app/tests/integration' { Push-Location $itDir; try { & uv run pytest -q --junitxml=$xml } finally { Pop-Location } } (Join-Path $IntDir 'integration.log')
        # 2단계: 장애 주입(TS-S3-04·CM-06·CM-07·CM-13). 대상이 재시작되면 위 port-forward 가 끊기므로 맨 마지막에 돌리고, 테스트가 임시 port-forward 를 직접 연다
        if (-not $SkipDisruptive) {
            $xml2 = Join-Path $IntDir 'integration-disruptive--pytest.xml'
            Run-Step 'integration' 'integration -m disruptive' { Push-Location $itDir; try { & uv run pytest -q -m 'disruptive and not p7' --junitxml=$xml2 } finally { Pop-Location } } (Join-Path $IntDir 'integration-disruptive.log')
        }
    }
    finally {
        foreach ($p in $procs) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
        foreach ($k in 'IT_PG_PASSWORD', 'IT_NEO4J_PASSWORD', 'IT_LITELLM_MASTER_KEY') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
        Write-Host '    port-forward 정리 완료'
    }
}

# ── 3. 요약(JUnit XML 에서 직접 센다) ───────────────────
$u = Count-JUnit $UnitDir ''; $it = Count-JUnit $IntDir ''
$uSec = ($rows | Where-Object Layer -eq 'unit' | Measure-Object Seconds -Sum).Sum
$iSec = ($rows | Where-Object Layer -eq 'integration' | Measure-Object Seconds -Sum).Sum
$md = @("# 테스트 실행 요약 — RUN_TS $RunTs", '', '| 층 | 총계 | 통과 | 실패 | 건너뜀 | 소요(s) |', '|---|---|---|---|---|---|',
    "| 단위 | $($u.total) | $($u.passed) | $($u.failed) | $($u.skipped) | $uSec |",
    "| 통합 | $($it.total) | $($it.passed) | $($it.failed) | $($it.skipped) | $iSec |", '',
    '| 층 | 대상 | 종료 코드 | 소요(s) |', '|---|---|---|---|')
$md += $rows | ForEach-Object { "| $($_.Layer) | $($_.Name) | $($_.Exit) | $($_.Seconds) |" }
[IO.File]::WriteAllText((Join-Path $Out 'summary.md'), (($md -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
$md | ForEach-Object { Write-Host $_ }
if (($rows | Where-Object { $_.Exit -ne 0 }).Count -or $u.failed -or $it.failed) { exit 1 }
