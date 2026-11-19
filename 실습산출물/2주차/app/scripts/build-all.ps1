# W1-P6-01 이미지 6개 빌드 → 크기 기록 → k3d image import → (선택) trivy 치명 취약점 스캔
# 사용: 산출물 루트(실습산출물/1주차)에서  powershell -ExecutionPolicy Bypass -File app/scripts/build-all.ps1 [-Scan] [-NoImport]
# 태그: retail/<서비스>:<git 짧은 SHA> 와 retail/<서비스>:<Version>. 레지스트리 없이 k3d image import 로 반입한다.
# 빌드 컨텍스트는 모두 app/ (서비스별 Dockerfile.dockerignore 가 들일 파일을 고른다).
[CmdletBinding()]
param(
    [string]$Version = '0.1.0',
    [string]$Cluster = 'retail',
    [switch]$Scan,
    [switch]$NoImport,
    [string]$TrivyImage = 'aquasec/trivy:0.76.2',
    [string[]]$Services = @('api-gateway', 'chat-service', 'catalog-service', 'agent-orchestrator', 'retrieval-service', 'web')
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$App = Join-Path $Root 'app'
$RunTs = Get-Date -Format 'yyMMddHHmm'
$EvDir = Join-Path $Root 'P6_빌드\evidence'
New-Item -ItemType Directory -Force $EvDir | Out-Null
$Log = Join-Path $EvDir "W1-P6-01_build_$RunTs.log"
$env:DOCKER_BUILDKIT = '1'

function Invoke-Native([scriptblock]$Cmd, [string]$What) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $Cmd *>&1 | Tee-Object -FilePath $Log -Append | Out-Null
    $code = $LASTEXITCODE; $ErrorActionPreference = $prev
    if ($code -ne 0) { throw "$What 실패(exit $code) — 로그: $Log" }
}

$sha = (git -C $Root rev-parse --short HEAD).Trim()
if (git -C $Root status --porcelain -- app) { Write-Warning "app/ 에 커밋되지 않은 변경이 있습니다 — 이미지가 SHA $sha 와 다를 수 있습니다(재현성)" }
Write-Host "RUN_TS=$RunTs  SHA=$sha  Version=$Version"

$rows = @()
foreach ($s in $Services) {
    $df = Join-Path $App "services\$s\Dockerfile"
    if (-not (Test-Path $df)) { throw "Dockerfile 없음: $df" }
    $img = "retail/$s"
    Write-Host "==> $s 빌드"
    $sw = [Diagnostics.Stopwatch]::StartNew()
    Invoke-Native { docker build -f $df -t "${img}:$sha" -t "${img}:$Version" --label "org.opencontainers.image.revision=$sha" --label "org.opencontainers.image.version=$Version" $App } "$s 빌드"
    $sw.Stop()
    $size = [int64](docker image inspect "${img}:$Version" --format '{{.Size}}')
    $user = (docker image inspect "${img}:$Version" --format '{{.Config.User}}').Trim()
    $hc = [bool](docker image inspect "${img}:$Version" --format '{{if .Config.Healthcheck}}yes{{end}}')
    $scanTxt = '-'
    if ($Scan) {
        Write-Host "    trivy 스캔(CRITICAL)"
        $json = docker run --rm -v //var/run/docker.sock:/var/run/docker.sock $TrivyImage image --quiet --severity CRITICAL --format json "${img}:$Version" 2>$null
        if ($LASTEXITCODE -ne 0) { $scanTxt = '스캔 실패' }
        else {
            $r = ($json -join "`n") | ConvertFrom-Json
            $n = 0; foreach ($res in @($r.Results)) { $n += @($res.Vulnerabilities).Count }
            $scanTxt = "CRITICAL $n"
        }
    }
    $rows += [pscustomobject]@{ Image = $img; Tags = "$sha, $Version"; SizeMB = [math]::Round($size / 1MB, 1); User = $user; Healthcheck = $hc; Scan = $scanTxt; BuildSec = [math]::Round($sw.Elapsed.TotalSeconds) }
}

if (-not $NoImport) {
    Write-Host "==> k3d image import(-c $Cluster)"
    $tags = foreach ($s in $Services) { "retail/${s}:$sha"; "retail/${s}:$Version" }
    Invoke-Native { k3d image import @tags -c $Cluster } 'k3d image import'
}

$md = @("# W1-P6-01 이미지 빌드 — RUN_TS $RunTs (git $sha)", '',
    '| 이미지 | 태그 | 크기(MB) | 실행 사용자 | HEALTHCHECK | 스캔 결과 | 빌드(s) |', '|---|---|---|---|---|---|---|')
$md += $rows | ForEach-Object { "| $($_.Image) | $($_.Tags) | $($_.SizeMB) | $($_.User) | $($_.Healthcheck) | $($_.Scan) | $($_.BuildSec) |" }
[IO.File]::WriteAllText((Join-Path $EvDir "W1-P6-01_build_$RunTs.md"), (($md -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
$md | ForEach-Object { Write-Host $_ }
$bad = @($rows | Where-Object { -not $_.User -or $_.User -in @('root', '0') -or -not $_.Healthcheck })
if ($bad.Count) { Write-Warning "비루트·HEALTHCHECK 원칙 위반: $($bad.Image -join ', ')"; exit 1 }
