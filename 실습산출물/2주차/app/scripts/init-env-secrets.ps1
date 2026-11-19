# W1-P4-01 보조: 저장소 루트 .env 의 '비어 있는' 비밀 키만 무작위 값으로 채운다(로컬 전용 자격 증명).
# - 이미 값이 있는 키는 건드리지 않는다(멱등). 값은 화면·로그에 출력하지 않는다(R-3). 키 이름만 알려 준다.
# - .env 가 없으면 .env.example 을 복사해서 시작한다.
# 사용(사람이 직접 실행): powershell -ExecutionPolicy Bypass -File 실습산출물/1주차/app/scripts/init-env-secrets.ps1
$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
$EnvFile = Join-Path $Repo '.env'
if (-not (Test-Path $EnvFile)) { Copy-Item (Join-Path $Repo '.env.example') $EnvFile; Write-Host '.env.example → .env 복사' }
$keys = 'POSTGRES_PASSWORD', 'NEO4J_PASSWORD', 'LITELLM_MASTER_KEY'

function New-Secret([int]$Bytes = 24) {
    $b = New-Object byte[] $Bytes
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    # URL·셸 안전 문자만(영숫자) — base64 에서 + / = 제거
    return ([Convert]::ToBase64String($b) -replace '[+/=]', '')
}

$utf8 = New-Object System.Text.UTF8Encoding($false)
$lines = [Collections.Generic.List[string]]([IO.File]::ReadAllLines($EnvFile, $utf8))
$filled = @()
foreach ($k in $keys) {
    $idx = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "^\s*$k\s*=") { $idx = $i; break } }
    $val = if ($k -eq 'LITELLM_MASTER_KEY') { 'sk-' + (New-Secret) } else { New-Secret }
    if ($idx -lt 0) { $lines.Add("$k=$val"); $filled += $k }
    elseif ($lines[$idx] -match "^\s*$k\s*=\s*$") { $lines[$idx] = "$k=$val"; $filled += $k }
}
[IO.File]::WriteAllLines($EnvFile, $lines, $utf8)
if ($filled.Count) { Write-Host "채운 키: $($filled -join ', ') (값은 .env 에만 있음)" } else { Write-Host '채울 빈 키 없음 — 변경 없음' }
