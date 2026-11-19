# W1-P8-01 E2E 실행 — 배포된 서비스(Ingress)를 브라우저로 시나리오대로 조작하고 단계마다 캡처한다(app/tests/e2e, Playwright).
# 사용(산출물 루트 실습산출물/1주차 에서):
#   powershell -ExecutionPolicy Bypass -File app/scripts/e2e.ps1 [-BaseUrl http://localhost:8080] [-Grep TS-S1-01]
#   목업 리허설: -BaseUrl http://localhost:5173 -OutRoot <스크래치> -AllowMock -FaultMode mock-marker   (결과는 PASS 근거가 아니다)
# 결과: <OutRoot 기본 P8_검증/e2e>/<RUN_TS>/  — 단계 캡처 *.png · report/(HTML) · junit.xml · expected_captures.json · test-output/(trace)
# 종료 코드: 실패 1, 성공 0. TS-CM-27 은 기본으로 kubectl 로 ai-gateway 를 0→1 레플리카로 바꾼다(-FaultMode none 이면 주입하지 않음).
[CmdletBinding()]
param(
    [string]$BaseUrl = 'http://localhost:8080',
    [string]$Grep = '',
    [string]$OutRoot = '',
    [ValidateSet('kubectl', 'mock-marker', 'none')]
    [string]$FaultMode = 'kubectl',
    [switch]$AllowMock
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path          # 실습산출물/1주차
$E2E = Join-Path $Root 'app\tests\e2e'

# RUN_TS 는 실행 시작 때 한 번만 정한다(R-5, KST yyMMddHHmm). Playwright 설정·워커는 E2E_RUN_TS 로 같은 값을 쓴다.
$RunTs = [DateTime]::UtcNow.AddHours(9).ToString('yyMMddHHmm')
if (-not $OutRoot) { $OutRoot = if ($env:E2E_OUT_ROOT) { $env:E2E_OUT_ROOT } else { Join-Path $Root 'P8_검증\e2e' } }
$OutRoot = [IO.Path]::GetFullPath($OutRoot)
$RunDir = Join-Path $OutRoot $RunTs
if ((Test-Path $RunDir) -and (Get-ChildItem $RunDir -Filter *.png -ErrorAction SilentlyContinue)) {
    throw "결과 폴더에 이미 캡처가 있습니다: $RunDir (같은 분에 다시 실행했다면 1분 뒤 재실행)"
}
New-Item -ItemType Directory -Force $RunDir | Out-Null
Write-Host "RUN_TS=$RunTs  대상=$BaseUrl  결과=$RunDir"

Push-Location $E2E
try {
    # 1) 의존성: node_modules 가 없거나 lock 이 설치본보다 새로우면 npm ci
    $installed = Join-Path $E2E 'node_modules\.package-lock.json'
    $lock = Join-Path $E2E 'package-lock.json'
    if (-not (Test-Path $installed) -or ((Get-Item $lock).LastWriteTimeUtc -gt (Get-Item $installed).LastWriteTimeUtc)) {
        Write-Host '[1/3] npm ci'
        & npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw "npm ci 실패(exit $LASTEXITCODE)" }
    } else { Write-Host '[1/3] npm ci 건너뜀(설치본이 lock 과 같음)' }

    # 2) 브라우저: playwright-core/browsers.json 의 chromium 리비전이 이미 있으면 건너뛴다
    $bj = Get-Content (Join-Path $E2E 'node_modules\playwright-core\browsers.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $rev = ($bj.browsers | Where-Object { $_.name -eq 'chromium' }).revision
    $shellRev = ($bj.browsers | Where-Object { $_.name -eq 'chromium-headless-shell' }).revision
    $bp = if ($env:PLAYWRIGHT_BROWSERS_PATH) { $env:PLAYWRIGHT_BROWSERS_PATH } else { Join-Path $env:LOCALAPPDATA 'ms-playwright' }
    if ((Test-Path (Join-Path $bp "chromium-$rev")) -and (Test-Path (Join-Path $bp "chromium_headless_shell-$shellRev"))) {
        Write-Host "[2/3] chromium-$rev 설치돼 있음 — 설치 건너뜀"
    } else {
        Write-Host "[2/3] npx playwright install chromium (리비전 $rev)"
        & npx.cmd playwright install chromium
        if ($LASTEXITCODE -ne 0) { throw "playwright install 실패(exit $LASTEXITCODE)" }
    }

    # 3) 테스트 실행
    $env:E2E_RUN_TS = $RunTs
    $env:E2E_BASE_URL = $BaseUrl
    $env:E2E_OUT_ROOT = $OutRoot
    $env:E2E_FAULT_MODE = $FaultMode
    $env:E2E_ALLOW_MOCK = if ($AllowMock) { '1' } else { '0' }
    # FORCE_COLOR 와 함께 있으면 Node 가 경고를 stderr 로 내 PowerShell 5.1 이 NativeCommandError 로 감싼다
    Remove-Item Env:NO_COLOR -ErrorAction SilentlyContinue
    $pwArgs = @('playwright', 'test')
    if ($Grep) { $pwArgs += @('--grep', $Grep) }
    Write-Host "[3/3] npx $($pwArgs -join ' ')"
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & npx.cmd @pwArgs
    $pwExit = $LASTEXITCODE
    $ErrorActionPreference = $prev
} finally {
    Pop-Location
}

# ---- 요약
$fail = $false
$junit = Join-Path $RunDir 'junit.xml'
$expectedFile = Join-Path $RunDir 'expected_captures.json'
$cases = @()
if (Test-Path $junit) {
    [xml]$x = Get-Content $junit -Raw -Encoding UTF8
    foreach ($tc in $x.SelectNodes('//testcase')) {
        $status = if ($tc.SelectSingleNode('failure') -or $tc.SelectSingleNode('error')) { 'FAIL' } elseif ($tc.SelectSingleNode('skipped')) { 'SKIP' } else { 'PASS' }
        $id = if ($tc.name -match '^(TS-(S[1-4]|CM)-\d{2})') { $Matches[1] } else { $tc.name }
        $cases += [pscustomobject]@{ Id = $id; Name = $tc.name; Status = $status; Seconds = [math]::Round([double]$tc.time, 1) }
    }
} else {
    Write-Host "junit.xml 이 없습니다: $junit (전역 준비 단계에서 멈췄을 수 있음)" -ForegroundColor Red
    $fail = $true
}
$pass = @($cases | Where-Object Status -eq 'PASS').Count
$failed = @($cases | Where-Object Status -eq 'FAIL')
$skip = @($cases | Where-Object Status -eq 'SKIP').Count

Write-Host ''
Write-Host "==== E2E 요약 (RUN_TS=$RunTs) ===="
$cases | Format-Table Id, Status, Seconds, Name -AutoSize | Out-String -Width 200 | Write-Host
Write-Host ("시나리오 {0}건 · 통과 {1} · 실패 {2} · 건너뜀 {3}" -f $cases.Count, $pass, $failed.Count, $skip)

# 캡처 대조: 실행한 시나리오의 문서 단계 합계 = 캡처 파일 수, 이름 일치
$pngs = @(Get-ChildItem $RunDir -Filter *.png -File | ForEach-Object Name)
$nameRe = '^TS-(S[1-4]|CM)-\d{2}_\d{2}_[^\s\\/:*?"<>|_][^\s\\/:*?"<>|]*\.png$'
$badNames = @($pngs | Where-Object { $_ -notmatch $nameRe })
if (Test-Path $expectedFile) {
    $exp = Get-Content $expectedFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $ran = @($cases | ForEach-Object Id)
    $scope = @($exp.scenarios | Where-Object { $ran -contains $_.id })
    $want = @($scope | ForEach-Object { $_.steps } | ForEach-Object { $_ })
    $missing = @($want | Where-Object { $pngs -notcontains $_ })
    $extra = @($pngs | Where-Object { $want -notcontains $_ })
    $countOk = ($pngs.Count -eq $want.Count) -and -not $missing -and -not $extra
    $docNote = if ($scope.Count -eq $exp.scenario_count) { "문서 E2E 단계 합계 $($exp.step_total)(§0 표기 $($exp.declared_step_total))" } else { "실행한 $($scope.Count)개 시나리오의 문서 단계 합계" }
    Write-Host ("캡처 파일 수 {0} = {1} {2} : {3}" -f $pngs.Count, $docNote, $want.Count, $(if ($countOk) { '일치' } else { '불일치' }))
    if ($missing) { Write-Host "  빠진 캡처: $($missing -join ', ')" -ForegroundColor Yellow }
    if ($extra) { Write-Host "  문서에 없는 캡처: $($extra -join ', ')" -ForegroundColor Yellow }
    if (-not $countOk) { $fail = $true }
    foreach ($k in 'doc_not_in_screen_spec', 'doc_not_in_web_code', 'screen_spec_not_in_web_code') {
        $v = @($exp.testid_check.$k)
        if ($v.Count) { Write-Host "  testid 불일치 $k : $($v -join ', ')" -ForegroundColor Yellow }
    }
} else {
    Write-Host "expected_captures.json 이 없습니다 — 캡처 수 대조 불가" -ForegroundColor Red
    $fail = $true
}
Write-Host ("파일 이름 규칙(테스트ID_단계2자리_설명.png) : {0}" -f $(if ($badNames) { "위반 $($badNames -join ', ')" } else { "전부 일치($($pngs.Count)개)" }))
if ($badNames) { $fail = $true }
$folderOk = (Split-Path $RunDir -Leaf) -match '^\d{10}$'
Write-Host ("결과 폴더 이름 10자리 숫자 : {0} ({1})" -f $(if ($folderOk) { '일치' } else { '불일치' }), (Split-Path $RunDir -Leaf))
if (-not $folderOk) { $fail = $true }

# 실패한 테스트의 trace·스크린샷 경로
if ($failed.Count) {
    Write-Host ''
    Write-Host '실패한 테스트의 trace·스크린샷:' -ForegroundColor Red
    $outDir = Join-Path $RunDir 'test-output'
    foreach ($f in $failed) {
        Write-Host "- $($f.Name)"
        $dirs = @(Get-ChildItem $outDir -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "*$($f.Id)*" })
        foreach ($d in $dirs) {
            Get-ChildItem $d.FullName -File -Recurse | Where-Object { $_.Extension -in '.zip', '.png' } | ForEach-Object { Write-Host "    $($_.FullName)" }
        }
        Get-ChildItem $RunDir -Filter "$($f.Id)_*.png" -File | ForEach-Object { Write-Host "    단계 캡처: $($_.FullName)" }
    }
    Write-Host "  trace 보기: npx playwright show-trace <trace.zip>  /  HTML 리포트: $(Join-Path $RunDir 'report\index.html')"
}

if ($pwExit -ne 0 -or $failed.Count -gt 0 -or $fail) { Write-Host 'E2E 결과: FAIL' -ForegroundColor Red; exit 1 }
Write-Host 'E2E 결과: PASS' -ForegroundColor Green
exit 0
