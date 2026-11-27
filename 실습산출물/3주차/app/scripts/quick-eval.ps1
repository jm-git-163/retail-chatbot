# W2-P1-01 빠른 품질 측정 실행기 — app/eval/quick_eval.py 를 RUN_TS 한 번 정해서 실행한다.
# 사용: 산출물 루트(실습산출물/2주차)에서  powershell -ExecutionPolicy Bypass -File app/scripts/quick-eval.ps1
# - 심사 모델(chat-large)은 AI Gateway 로 호출한다. localhost:4000 이 응답하지 않으면 kubectl port-forward 를 잠시 띄웠다가 끝나면 내린다.
# - 심사 키: 환경 변수 LITELLM_MASTER_KEY 가 없으면 K8s Secret ai/retail-secrets 에서 읽어 자식 프로세스 환경으로만 넘긴다
#   (test-all.ps1 Get-SecretValue 와 같은 방식). .env 파일은 읽지 않는다. 값은 출력하지 않는다(R-3).
# - 결과: P1_기획/quick-eval/<RUN_TS>/{results.jsonl, metrics.json, run.txt}  (*.log 는 .gitignore 대상이라 .txt 로 남긴다)
[CmdletBinding()]
param(
    [string]$BaseUrl = 'http://localhost:8080',
    [string]$JudgeUrl = 'http://localhost:4000',
    [string]$RetrievalUrl = '',
    [string]$RunTs = (Get-Date -Format 'yyMMddHHmm'),
    [switch]$NoJudge,
    [switch]$NoPortForward,
    [switch]$CalibrateOnly,          # 평가 없이 심사 보정 점검(judge_calibration.py)만 RUN_TS 폴더에 실행
    [switch]$Calibrate,              # 평가 뒤 심사 보정 점검도 실행
    [int]$Limit = 0
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path          # 실습산출물/2주차
$OutRoot = Join-Path $Root 'P1_기획\quick-eval'
$OutDir = Join-Path $OutRoot $RunTs
New-Item -ItemType Directory -Force $OutDir | Out-Null
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Test-Http([string]$Url) {
    try { Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5 | Out-Null; return $true }
    catch { return [bool]$_.Exception.Response }                      # 401·404 등 응답이 오면 살아 있음
}
function Write-Line([string]$Path, [string]$Text) {
    # UTF-8(BOM 없음)·LF 로 한 줄 추가 — Add-Content/Tee-Object 는 5.1 에서 BOM·CRLF·UTF-16 을 쓴다
    [IO.File]::AppendAllText($Path, "$Text`n", $utf8)
}
function Invoke-Py([string[]]$PyArgs, [string]$LogPath) {
    # 화면 출력은 Write-Host(파이프라인으로 내보내면 함수 반환값에 섞인다)
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $script:py @PyArgs 2>&1 | ForEach-Object { Write-Host "$_"; Write-Line $LogPath "$_" }
    $ErrorActionPreference = $prev
    return $LASTEXITCODE
}

# 1. 심사 키(값 비출력) — K8s Secret 에서만
if (-not $NoJudge -and -not $env:LITELLM_MASTER_KEY) {
    $b64 = kubectl -n ai get secret retail-secrets -o 'jsonpath={.data.LITELLM_MASTER_KEY}'
    if ($LASTEXITCODE -eq 0 -and $b64) {
        $env:LITELLM_MASTER_KEY = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
        Write-Host 'LITELLM_MASTER_KEY: Secret ai/retail-secrets 에서 읽음(값 비출력)'
    } else { Write-Warning 'LITELLM_MASTER_KEY 를 Secret 에서 읽지 못함 — 환경 변수로 직접 설정하세요. 심사 호출이 401 로 실패할 수 있음' }
}

# 2. 심사용 AI Gateway 포트 포워드(필요할 때만)
$pf = $null
if (-not $NoJudge -and -not $NoPortForward -and -not (Test-Http "$JudgeUrl/health/liveliness")) {
    if (Get-Command kubectl -ErrorAction SilentlyContinue) {
        Write-Host 'AI Gateway port-forward 4000 시작'
        $pf = Start-Process kubectl -ArgumentList '-n', 'ai', 'port-forward', 'svc/ai-gateway', '4000:4000' -PassThru -WindowStyle Hidden
        Start-Sleep -Seconds 3
    } else { Write-Warning 'kubectl 없음 — 심사 호출이 실패할 수 있음' }
}

# 3. 실행
try {
    $script:py = if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } else { 'py' }
    $calArgs = @('-X', 'utf8', (Join-Path $Root 'app\eval\judge_calibration.py'), '--out', $OutDir, '--judge-url', $JudgeUrl)
    if ($CalibrateOnly) { exit (Invoke-Py $calArgs (Join-Path $OutDir 'calibration.txt')) }
    $argsList = @('-X', 'utf8', (Join-Path $Root 'app\eval\quick_eval.py'), '--base-url', $BaseUrl, '--judge-url', $JudgeUrl,
        '--out-root', $OutRoot, '--run-ts', $RunTs)
    if ($NoJudge) { $argsList += '--no-judge' }
    if ($RetrievalUrl) { $argsList += @('--retrieval-url', $RetrievalUrl) }
    if ($Limit -gt 0) { $argsList += @('--limit', "$Limit") }
    Write-Host "RUN_TS=$RunTs  대상=$BaseUrl  심사=$JudgeUrl (chat-large)"
    $code = Invoke-Py $argsList (Join-Path $OutDir 'run.txt')
    if ($Calibrate) { Invoke-Py $calArgs (Join-Path $OutDir 'calibration.txt') | Out-Null }
    Write-Host "종료 코드 $code (0=모든 문항 수집, 2=수집 실패 있음) · 결과 $OutDir"
    exit $code
} finally {
    if ($pf -and -not $pf.HasExited) { Stop-Process -Id $pf.Id -Force; Write-Host 'port-forward 종료' }
}
