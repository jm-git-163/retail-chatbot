<#
.SYNOPSIS
  W1-P3-02 SQL 적용 시험 — 임시 PostgreSQL 컨테이너에 catalog·chat V1 마이그레이션과 시드 INSERT를 적용하고
  테이블 수·행 수·제약·KST 경계·chat 규칙을 기대값과 대조한다(하나라도 다르면 FAIL).
.DESCRIPTION
  1) 비밀번호를 실행 시 무작위로 만든다(화면·파일에 출력하지 않음, R-3)
  2) docker run --rm -d --name pgtest postgres:<Tag>
  3) psql 로 catalog V1 → chat V1 → 시드 INSERT 적용(ON_ERROR_STOP)
  4) 테이블 수(catalog 9·chat 3·chat 뷰 1)·시드 행 수를 기대값과 대조
  5) 제약 음성 시험: 거부되고, 오류 메시지에 기대한 제약 이름이 있어야 통과
  6) KST 경계(D-5): 판정식을 세션 시간대 3종(Asia/Seoul·UTC·America/Los_Angeles)에서 실행해 같은 결과인지 대조
  7) chat 규칙: message.seq 정렬, feedback 재평가(덮어쓰기·updated_at), feedback_stats intent NULL 0행
  8) 소재 검색: materials GIN 결과·실행 계획, pg_trgm 실측(근거 기록용, 마이그레이션에는 넣지 않음)
  9) 성공·실패와 관계없이 컨테이너 삭제, 남은 개수 기록
.PARAMETER Tag
  postgres 이미지 태그. versions.lock.md(0주차)가 생기면 그 값을 쓴다(TBD-08).
.EXAMPLE
  powershell -File app/scripts/test-sql.ps1 -Tag 17.2-alpine -Out P3_설계/evidence/W1-P3-02_sql_<RUN_TS>.txt
#>
param(
    [string]$Tag = "17.2-alpine",
    [string]$Out = ""
)
$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1은 외부 프로그램 파이프를 ASCII로 보낸다 → 한글 시드가 '?'로 깨지므로 UTF-8로 고정
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$root = Resolve-Path (Join-Path $PSScriptRoot "../..")
$catalog = Join-Path $root "app/services/catalog-service/src/main/resources/db/migration/V1__init.sql"
$chat = Join-Path $root "app/services/chat-service/src/main/resources/db/migration/V1__init.sql"
$inserts = Join-Path ([IO.Path]::GetTempPath()) ("seed_inserts_{0}.sql" -f ([guid]::NewGuid().ToString("N")))
$name = "pgtest"
$log = New-Object System.Collections.Generic.List[string]
$fails = New-Object System.Collections.Generic.List[string]
function Log([string]$m) { $log.Add($m); Write-Output $m }
function Expect([string]$label, [string]$got, [string]$want) {
    if ($got -eq $want) { Log "  OK   $label = $got" }
    else { Log "  FAIL $label = '$got' (기대 '$want')"; $fails.Add($label) }
}
# psql 한 문장 실행 → 결과 문자열(-tA). $tz 를 주면 그 세션 시간대로 실행
function Q([string]$sql, [string]$tz = "") {
    if ($tz) { $r = docker exec -e "PGOPTIONS=-c timezone=$tz" $name psql -U postgres -v ON_ERROR_STOP=1 -tAq -c $sql }
    else { $r = docker exec $name psql -U postgres -v ON_ERROR_STOP=1 -tAq -c $sql }
    if ($LASTEXITCODE -ne 0) { throw "쿼리 실패: $sql" }
    return (($r | Out-String).Trim())
}
# 거부되어야 하는 문장 → 종료 코드 ≠ 0 이고 메시지에 $want(제약 이름 등)가 있어야 통과
function Neg([string]$label, [string]$sql, [string]$want) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"   # 5.1: psql stderr 가 예외로 바뀌지 않게
    $msg = (docker exec $name psql -U postgres -v ON_ERROR_STOP=1 -q -c $sql 2>&1 | Out-String).Trim()
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $first = ($msg -split "`n")[0].Trim()
    if ($code -eq 0) { Log "  FAIL $label — 거부되지 않음"; $fails.Add($label) }
    elseif ($msg -notmatch [regex]::Escape($want)) { Log "  FAIL $label — 거부됐지만 기대 '$want' 없음: $first"; $fails.Add($label) }
    else { Log "  OK   $label — 거부, '$want' 확인: $first" }
}

$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$pw = [Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x'

try {
    Log "# W1-P3-02 SQL 적용 시험 — postgres:$Tag ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))"
    Log "`$ uv run --with pyyaml --with pglast app/tools/check_data.py --inserts <임시파일>"
    $env:PYTHONIOENCODING = "utf-8"
    uv run -q --with pyyaml --with pglast (Join-Path $root "app/tools/check_data.py") --inserts $inserts | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "check_data 실패 — SQL 시험 중단" }

    Log "`$ docker run --rm -d --name $name -e POSTGRES_PASSWORD=<무작위> postgres:$Tag"
    docker run --rm -d --name $name -e "POSTGRES_PASSWORD=$pw" "postgres:$Tag" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker run 실패" }
    $ready = $false
    foreach ($i in 1..60) {
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        docker exec $name pg_isready -U postgres -q 2>$null
        $code = $LASTEXITCODE; $ErrorActionPreference = $prev
        if ($code -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "PostgreSQL 준비 시간 초과(60초)" }
    Start-Sleep -Seconds 2   # 초기화 스크립트 후 재시작 구간 회피
    Log "PostgreSQL 준비 완료: $(Q 'select version()')"
    Log "  DB 기본 시간대(SHOW timezone): $(Q 'show timezone') — 판정식은 이 값과 무관해야 한다(§4)"

    foreach ($pair in @(@("catalog V1", $catalog), @("chat V1", $chat), @("시드 INSERT", $inserts))) {
        Log "`$ psql -v ON_ERROR_STOP=1 < $($pair[0])"
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $outp = Get-Content -Raw -Encoding UTF8 $pair[1] | docker exec -i $name psql -U postgres -v ON_ERROR_STOP=1 -q 2>&1 | Out-String
        $code = $LASTEXITCODE; $ErrorActionPreference = $prev
        if ($outp.Trim()) { Log "  $($outp.Trim())" }
        if ($code -ne 0) { throw "$($pair[0]) 적용 실패" }
        Log "  → OK"
    }

    Log "`$ 1) 테이블·뷰 수(기대값 대조)"
    Expect "catalog BASE TABLE 수" (Q "select count(*) from information_schema.tables where table_schema='catalog' and table_type='BASE TABLE'") "9"
    Expect "chat BASE TABLE 수" (Q "select count(*) from information_schema.tables where table_schema='chat' and table_type='BASE TABLE'") "3"
    Expect "chat 뷰 수" (Q "select count(*) from information_schema.views where table_schema='chat'") "1"

    Log "`$ 2) 시드 행 수(기대값 대조)"
    $want = [ordered]@{ product = 30; category = 6; brand = 5; promotion = 6; promotion_product = 10; store = 3; store_product = 26; product_pair = 8; policy_doc = 9 }
    foreach ($t in $want.Keys) { Expect "catalog.$t 행 수" (Q "select count(*) from catalog.$t") "$($want[$t])" }
    Expect "한글 확인 P-1023 name" (Q "select name from catalog.product where id='P-1023'") "린넨 레귤러 셔츠"
    Expect "P-1023 price" (Q "select price from catalog.product where id='P-1023'") "45000"
    Expect "리빙 그룹 카테고리" (Q "select string_agg(id, ',' order by id) from catalog.category where group_name='리빙'") "C-BEDDING,C-RUG"

    Log "`$ 3) 제약 음성 시험(거부 + 기대 제약 이름 대조)"
    Neg "프로모션 대상 상품·카테고리 동시" "insert into catalog.promotion_product (promotion_id, product_id, category_id) values ('PR-2026-07','P-1001','C-SHIRT')" "promotion_product_check"
    Neg "할인율 95%" "insert into catalog.promotion (id,name,discount_type,discount_value,starts_on,ends_on,channel) values ('PR-2026-X','x','percent',95,'2026-01-01','2026-01-02','all')" "promotion_check1"
    Neg "channel 'app'" "insert into catalog.promotion (id,name,discount_type,discount_value,starts_on,ends_on,channel) values ('PR-2026-Y','x','percent',5,'2026-01-01','2026-01-02','app')" "promotion_channel_check"
    Neg "카테고리 부모 = 자기 자신" "update catalog.category set parent_id='C-SHIRT' where id='C-SHIRT'" "category_parent_not_self"
    Neg "카테고리 group_name '가구'" "insert into catalog.category (id,name,group_name) values ('C-SOFA','소파','가구')" "category_group_name_check"
    Neg "user_type 'admin'" "insert into chat.conversation (user_type) values ('admin')" "conversation_user_type_check"
    # chat 고정 픽스처(UUID 고정)
    $cv = "00000000-0000-0000-0000-0000000000c1"
    $mu = "00000000-0000-0000-0000-0000000000a1"
    $ma = "00000000-0000-0000-0000-0000000000a2"
    Q "insert into chat.conversation (id, user_type, title) values ('$cv','customer','린넨 셔츠 할인 문의')" | Out-Null
    Q "insert into chat.message (id, conversation_id, role, content, created_at) values ('$mu','$cv','user','이 셔츠 할인돼요?','2026-11-14 10:00:00+09')" | Out-Null
    Q "insert into chat.message (id, conversation_id, role, content, intent, created_at) values ('$ma','$cv','assistant','PR-2026-11D 10% 진행 중입니다.','S2','2026-11-14 10:00:00+09')" | Out-Null
    Neg "assistant 메시지 intent NULL" "insert into chat.message (conversation_id, role, content) values ('$cv','assistant','x')" "message_assistant_intent"
    Neg "user 메시지에 intent" "insert into chat.message (conversation_id, role, content, intent) values ('$cv','user','x','S1')" "message_user_fields_null"
    Neg "intent 'S5'" "insert into chat.message (conversation_id, role, content, intent) values ('$cv','assistant','x','S5')" "message_intent_check"
    Neg "user 메시지에 피드백" "insert into chat.feedback (message_id, rating) values ('$mu','up')" "feedback is allowed only on assistant messages"
    Neg "rating 'like'" "insert into chat.feedback (message_id, rating) values ('$ma','like')" "feedback_rating_check"
    Neg "message.seq 직접 지정(GENERATED ALWAYS)" "insert into chat.message (seq, conversation_id, role, content) values (1,'$cv','user','x')" "GENERATED ALWAYS"

    Log "`$ 4) KST 경계(D-5 판정식, 세션 시간대 3종에서 같은 결과여야 함)"
    $cases = @(
        @("2026-11-14T12:00:00+09:00", "PR-2026-11A,PR-2026-11B,PR-2026-11C,PR-2026-11D", "고정 시계 기준일"),
        @("2026-11-30T23:59:59+09:00", "PR-2026-11B,PR-2026-11C,PR-2026-11D", "11D 종료일 마지막 초 → 진행 중"),
        @("2026-12-01T00:00:00+09:00", "PR-2026-11C", "다음 날 0시 → 11D·11B 종료"),
        @("2026-11-30T15:30:00Z", "PR-2026-11C", "UTC 표기(= KST 12-01 00:30) → KST 기준 11C만")
    )
    foreach ($c in $cases) {
        $at = $c[0]
        $sql = "select coalesce(string_agg(id, ',' order by id), '-') from catalog.promotion where starts_on <= ('$at'::timestamptz AT TIME ZONE 'Asia/Seoul')::date and ends_on >= ('$at'::timestamptz AT TIME ZONE 'Asia/Seoul')::date"
        foreach ($tz in @("Asia/Seoul", "UTC", "America/Los_Angeles")) {
            Expect "at=$at [세션 $tz] ($($c[2]))" (Q $sql $tz) $c[1]
        }
        $kst = Q "select ('$at'::timestamptz AT TIME ZONE 'Asia/Seoul')::date" "UTC"
        Log "       KST 날짜 = $kst"
    }
    $naive = Q "select coalesce(string_agg(id, ',' order by id), '-') from catalog.promotion where starts_on <= '2026-11-30T15:30:00Z'::timestamptz::date and ends_on >= '2026-11-30T15:30:00Z'::timestamptz::date" "UTC"
    Log "  (참고) 판정식 없이 ::date 만 쓰면 세션 UTC 에서 at=2026-11-30T15:30Z → $naive  ← KST 로는 이미 종료된 11B·11D 가 진행 중으로 나옴(그래서 식을 고정)"

    Log "`$ 5) chat 규칙"
    $m3 = "00000000-0000-0000-0000-0000000000a3"
    Q "insert into chat.message (id, conversation_id, role, content, created_at) values ('$m3','$cv','user','고마워요','2026-11-14 10:00:00+09')" | Out-Null
    Expect "같은 created_at 3건의 seq 순서" (Q "select string_agg(right(id::text, 2), ',' order by seq) from chat.message where conversation_id='$cv'") "a1,a2,a3"
    Log "  실행 계획(대화별 재조회): $((Q "set enable_seqscan=off; explain (costs off) select id from chat.message where conversation_id='$cv' order by seq") -replace "`r?`n", ' / ')"
    Q "insert into chat.feedback (message_id, rating) values ('$ma','up') on conflict (message_id) do update set rating = excluded.rating" | Out-Null
    Start-Sleep -Milliseconds 1100
    Q "insert into chat.feedback (message_id, rating) values ('$ma','down') on conflict (message_id) do update set rating = excluded.rating" | Out-Null
    Expect "재평가 후 feedback 행 수" (Q "select count(*) from chat.feedback where message_id='$ma'") "1"
    Expect "재평가 후 rating(마지막 값)" (Q "select rating from chat.feedback where message_id='$ma'") "down"
    Expect "updated_at > created_at(트리거)" (Q "select (updated_at > created_at)::text from chat.feedback where message_id='$ma'") "true"
    Expect "feedback_stats intent NULL 행 수" (Q "select count(*) from chat.feedback_stats where intent is null") "0"
    Expect "feedback_stats S2" (Q "select intent || ' up=' || up || ' down=' || down from chat.feedback_stats") "S2 up=0 down=1"
    Expect "conversation.title 주석(D-6)" ((Q "select col_description('chat.conversation'::regclass, 2)") -match "마스킹").ToString() "True"

    Log "`$ 6) 소재 검색(F8)"
    Expect "materials @> {린넨} AND 셔츠 AND ≤ 50,000" (Q "select string_agg(id, ',' order by id) from catalog.product where materials @> array['린넨'] and category_id='C-SHIRT' and price <= 50000") "P-1003,P-1021,P-1023"
    $plan = Q "set enable_seqscan=off; explain (costs off) select id from catalog.product where materials @> array['린넨']"
    Log "  실행 계획(seqscan off): $($plan -replace "`r?`n", ' / ')"
    if ($plan -notmatch "ix_product_materials") { Log "  FAIL materials GIN 미사용"; $fails.Add("materials GIN") } else { Log "  OK   ix_product_materials 사용" }
    Log "  pg_trgm 실측(근거용 임시 테이블, 마이그레이션 아님):"
    Q "create extension if not exists pg_trgm" | Out-Null
    Log "    show_trgm('린넨 100%') = $(Q "select show_trgm('린넨 100%')::text")"
    Log "    datctype = $(Q "select datctype from pg_database where datname = current_database()")"
    Q "create table public.trgm_probe as select id, material from catalog.product; create index trgm_probe_ix on public.trgm_probe using gin (material gin_trgm_ops); analyze public.trgm_probe" | Out-Null
    Log "    plan ILIKE '%린넨%' = $((Q "set enable_seqscan=off; explain (analyze, costs off, timing off, summary off) select id from public.trgm_probe where material ilike '%린넨%'") -replace "`r?`n", ' / ')"
    Q "drop table public.trgm_probe; drop extension pg_trgm" | Out-Null

    if ($fails.Count -gt 0) { throw "기대값 불일치 $($fails.Count)건: $($fails -join '; ')" }
    Log "종합: PASS"
}
catch {
    Log "종합: FAIL — $($_.Exception.Message)"
    $script:failed = $true
}
finally {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    docker rm -f $name 2>$null | Out-Null
    $ErrorActionPreference = $prev
    Log "`$ docker rm -f $name → 컨테이너 삭제, 남은 pgtest: $((docker ps -a --filter name=^/$name$ -q | Measure-Object).Count)"
    Remove-Item -ErrorAction SilentlyContinue $inserts
    if ($Out) { $log | Out-File -Encoding utf8 (Join-Path $root $Out) }
}
if ($script:failed) { exit 1 }
