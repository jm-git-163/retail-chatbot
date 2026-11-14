<#
.SYNOPSIS
  W1-P3-02 SQL 적용 시험 — 임시 PostgreSQL 컨테이너에 catalog·chat V1 마이그레이션과 시드 INSERT를 적용하고 테이블 수를 보고한다.
.DESCRIPTION
  1) 비밀번호를 실행 시 무작위로 만든다(화면·파일에 출력하지 않음, R-3)
  2) docker run --rm -d --name pgtest postgres:<Tag>
  3) psql 로 catalog V1 → chat V1 → 시드 INSERT(제약 검증) 적용, 실패 시 즉시 중단(ON_ERROR_STOP)
  4) 스키마별 테이블 수·시드 행 수 보고
  5) 성공·실패와 관계없이 컨테이너 삭제
.PARAMETER Tag
  postgres 이미지 태그. versions.lock.md(0주차)가 생기면 그 값을 쓴다(TBD-08).
.EXAMPLE
  pwsh app/scripts/test-sql.ps1 -Tag 17.2-alpine -Out P3_설계/evidence/W1-P3-02_sql_<RUN_TS>.txt
#>
param(
    [string]$Tag = "17.2-alpine",
    [string]$Out = ""
)
$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1은 외부 프로그램 파이프를 ASCII로 보낸다 → 한글 시드가 '?'로 깨지므로 UTF-8로 고정
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$root =Resolve-Path (Join-Path $PSScriptRoot "../..")
$catalog = Join-Path $root "app/services/catalog-service/src/main/resources/db/migration/V1__init.sql"
$chat = Join-Path $root "app/services/chat-service/src/main/resources/db/migration/V1__init.sql"
$inserts = Join-Path ([IO.Path]::GetTempPath()) ("seed_inserts_{0}.sql" -f ([guid]::NewGuid().ToString("N")))
$name = "pgtest"
$log = New-Object System.Collections.Generic.List[string]
function Log([string]$m) { $log.Add($m); Write-Output $m }

$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$pw = [Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x'

try {
    Log "# W1-P3-02 SQL 적용 시험 — postgres:$Tag ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))"
    Log "`$ uv run --with pyyaml --with pglast app/tools/check_data.py --inserts <임시파일>"
    $env:PYTHONIOENCODING = "utf-8"
    uv run --with pyyaml --with pglast (Join-Path $root "app/tools/check_data.py") --inserts $inserts | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "check_data 실패 — SQL 시험 중단" }

    Log "`$ docker run --rm -d --name $name -e POSTGRES_PASSWORD=<무작위> postgres:$Tag"
    docker run --rm -d --name $name -e "POSTGRES_PASSWORD=$pw" "postgres:$Tag" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker run 실패" }

    $ready = $false
    foreach ($i in 1..60) {
        docker exec $name pg_isready -U postgres -q 2>$null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "PostgreSQL 준비 시간 초과(60초)" }
    Log "PostgreSQL 준비 완료: $(docker exec $name psql -U postgres -tAc 'select version()')"

    foreach ($pair in @(@("catalog V1", $catalog), @("chat V1", $chat), @("시드 INSERT", $inserts))) {
        Log "`$ psql -v ON_ERROR_STOP=1 < $($pair[0])"
        Get-Content -Raw -Encoding UTF8 $pair[1] | docker exec -i $name psql -U postgres -v ON_ERROR_STOP=1 -q 2>&1 | ForEach-Object { Log "  $_" }
        if ($LASTEXITCODE -ne 0) { throw "$($pair[0]) 적용 실패" }
        Log "  → OK"
    }

    $q = "select table_schema, count(*) from information_schema.tables where table_schema in ('catalog','chat') and table_type='BASE TABLE' group by 1 order by 1"
    Log "`$ 테이블 수(BASE TABLE)"
    docker exec $name psql -U postgres -tA -F ' | ' -c $q | ForEach-Object { Log "  $_" }
    $v = "select count(*) from information_schema.views where table_schema='chat'"
    Log "  chat 뷰: $(docker exec $name psql -U postgres -tAc $v)"
    $rows = "select 'product', count(*) from catalog.product union all select 'category', count(*) from catalog.category union all select 'brand', count(*) from catalog.brand union all select 'promotion', count(*) from catalog.promotion union all select 'promotion_product', count(*) from catalog.promotion_product union all select 'store', count(*) from catalog.store union all select 'store_product', count(*) from catalog.store_product union all select 'product_pair', count(*) from catalog.product_pair union all select 'policy_doc', count(*) from catalog.policy_doc"
    $nm = docker exec $name psql -U postgres -tAc "select name from catalog.product where id='P-1023'"
    if ($nm.Trim() -ne "린넨 레귤러 셔츠") { throw "한글 인코딩 손상: P-1023 name = '$nm'" }
    Log "  한글 확인: P-1023 name = $nm"
    Log "`$ 시드 행 수"
    docker exec $name psql -U postgres -tA -F ' | ' -c $rows | ForEach-Object { Log "  $_" }

    # 제약 음성 시험: 잘못된 값은 거부되어야 한다
    Log "`$ 제약 음성 시험(거부되어야 정상)"
    $neg = @(
        "insert into catalog.promotion_product (promotion_id, product_id, category_id) values ('PR-2026-07','P-1001','C-SHIRT')",
        "insert into catalog.promotion (id,name,discount_type,discount_value,starts_on,ends_on,channel) values ('PR-2026-X','x','percent',95,'2026-01-01','2026-01-02','all')",
        "insert into chat.conversation (user_type) values ('admin')"
    )
    foreach ($s in $neg) {
        # 거부될 때 psql이 stderr에 쓰므로, 5.1에서 예외로 바뀌지 않게 이 구간만 Continue
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $msg = (docker exec $name psql -U postgres -v ON_ERROR_STOP=1 -q -c $s 2>&1 | Out-String).Trim()
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
        if ($code -eq 0) { throw "제약 누락: $s" }
        Log "  거부됨 OK: $($s.Substring(0, [Math]::Min(60, $s.Length)))… → $(($msg -split "`n")[0])"
    }
    Log "종합: PASS"
}
catch {
    Log "종합: FAIL — $($_.Exception.Message)"
    $script:failed = $true
}
finally {
    docker rm -f $name 2>$null | Out-Null
    Log "`$ docker rm -f $name → 컨테이너 삭제, 남은 pgtest: $((docker ps -a --filter name=^/$name$ -q | Measure-Object).Count)"
    Remove-Item -ErrorAction SilentlyContinue $inserts
    if ($Out) { $log | Out-File -Encoding utf8 (Join-Path $root $Out) }
}
if ($script:failed) { exit 1 }
