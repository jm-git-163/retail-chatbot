# W1-P4-01 검색 인덱스·그래프 스키마 적용(멱등) — ES kb-v1(+별칭 kb) · Qdrant kb_v1(+별칭 kb) · Neo4j 제약·인덱스
# 사용: 산출물 루트(실습산출물/1주차)에서  powershell -ExecutionPolicy Bypass -File app/scripts/apply-schemas.ps1
# 정의 파일은 W1-P3-02 산출물(app/platform/data)을 수정 없이 그대로 쓴다(README 의 적용 방법 표).
# PostgreSQL catalog·chat 스키마는 각 서비스 Flyway(V1__init.sql)가 만든다 — 여기서 만들지 않는다(이력 충돌 방지).
[CmdletBinding()]
param([int]$EsPort = 19200, [int]$QdrantPort = 16333)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Data = Join-Path $Root 'app\platform\data'
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Step($msg) { Write-Host "==> $msg" }
function Start-PortForward([string]$Svc, [int]$Local, [int]$Remote) {
    $p = Start-Process kubectl -ArgumentList @('-n', 'data', 'port-forward', "svc/$Svc", "${Local}:${Remote}") -PassThru -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        try { $c = New-Object Net.Sockets.TcpClient('127.0.0.1', $Local); $c.Close(); return $p } catch { Start-Sleep -Milliseconds 500 }
    }
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    throw "port-forward $Svc ${Local}:${Remote} 실패"
}
function Invoke-Json([string]$Method, [string]$Url, [string]$Body) {
    # 본문은 UTF-8 바이트로 보낸다(PowerShell 5.1 기본 인코딩 회피). 상태 코드와 본문을 함께 돌려준다.
    $req = [Net.HttpWebRequest]::Create($Url); $req.Method = $Method; $req.ContentType = 'application/json'
    if ($Body) { $b = $utf8.GetBytes($Body); $req.ContentLength = $b.Length; $s = $req.GetRequestStream(); $s.Write($b, 0, $b.Length); $s.Close() }
    try { $res = $req.GetResponse() } catch [Net.WebException] { $res = $_.Exception.Response; if (-not $res) { throw } }
    $code = [int]$res.StatusCode; $txt = (New-Object IO.StreamReader($res.GetResponseStream(), $utf8)).ReadToEnd(); $res.Close()
    return @{ code = $code; body = $txt }
}

$pfs = @()
try {
    # 1. Elasticsearch: 인덱스가 없을 때만 PUT /kb-v1 ← 파일 그대로(별칭 kb 포함)
    Step 'Elasticsearch kb-v1'
    $pfs += Start-PortForward 'elasticsearch' $EsPort 9200
    $es = "http://127.0.0.1:$EsPort"
    if ((Invoke-Json 'HEAD' "$es/kb-v1" $null).code -eq 200) { Write-Host '    이미 있음 — 건너뜀' }
    else {
        $r = Invoke-Json 'PUT' "$es/kb-v1" ([IO.File]::ReadAllText((Join-Path $Data 'es-index-kb.json'), $utf8))
        if ($r.code -ne 200) { throw "ES 인덱스 생성 실패 HTTP $($r.code): $($r.body)" }
        Write-Host '    생성(별칭 kb 포함)'
    }

    # 2. Qdrant: 적용 목록 ① 컬렉션(없을 때만) ② payload 인덱스(PUT, 반복 가능) ③ 별칭(없을 때만)
    Step 'Qdrant kb_v1'
    $pfs += Start-PortForward 'qdrant' $QdrantPort 6333
    $qd = "http://127.0.0.1:$QdrantPort"
    $q = [IO.File]::ReadAllText((Join-Path $Data 'qdrant-kb.json'), $utf8) | ConvertFrom-Json
    $name = $q.collection_name
    if ((Invoke-Json 'GET' "$qd/collections/$name" $null).code -eq 200) { Write-Host "    컬렉션 $name 이미 있음" }
    else {
        $r = Invoke-Json 'PUT' "$qd/collections/$name" ($q.collection | ConvertTo-Json -Depth 20 -Compress)
        if ($r.code -ne 200) { throw "Qdrant 컬렉션 생성 실패 HTTP $($r.code): $($r.body)" }
        Write-Host "    컬렉션 $name 생성"
    }
    foreach ($ix in $q.payload_indexes) {
        $r = Invoke-Json 'PUT' "$qd/collections/$name/index?wait=true" ($ix | ConvertTo-Json -Depth 10 -Compress)
        if ($r.code -ne 200) { throw "Qdrant 인덱스 $($ix.field_name) 실패 HTTP $($r.code): $($r.body)" }
    }
    Write-Host "    payload 인덱스 $(@($q.payload_indexes).Count)개 적용"
    $aliases = (Invoke-Json 'GET' "$qd/collections/$name/aliases" $null).body | ConvertFrom-Json
    $want = $q.alias.actions[0].create_alias.alias_name
    if (@($aliases.result.aliases | Where-Object { $_.alias_name -eq $want }).Count) { Write-Host "    별칭 $want 이미 있음" }
    else {
        $r = Invoke-Json 'POST' "$qd/collections/aliases" ($q.alias | ConvertTo-Json -Depth 10 -Compress)
        if ($r.code -ne 200) { throw "Qdrant 별칭 실패 HTTP $($r.code): $($r.body)" }
        Write-Host "    별칭 $want 생성"
    }

    # 3. Neo4j: 제약·인덱스 DDL(IF NOT EXISTS — 반복 가능). 비밀번호는 파드 안 환경 변수에서 읽는다(여기로 가져오지 않음)
    Step 'Neo4j 스키마'
    $ddl = [IO.File]::ReadAllText((Join-Path $Data 'neo4j-schema.cypher'), $utf8)
    # W2-P1-01: ① 파드 환경 변수 이름 NEO4J_PASSWORD → GRAPH_DB_PASSWORD (neo4j.yaml 주석 참고)
    # ② PS 5.1 의 네이티브 파이프는 BOM(U+FEFF)을 앞에 붙여 cypher-shell 이 첫 줄에서 구문 오류를 낸다 → 파이프 대신 base64 인자로 넘긴다
    $b64 = [Convert]::ToBase64String($utf8.GetBytes($ddl))
    kubectl -n data exec neo4j-0 -- sh -c "echo $b64 | base64 -d | cypher-shell -u neo4j -p `"`$GRAPH_DB_PASSWORD`" --format plain"
    if ($LASTEXITCODE -ne 0) { throw "Neo4j 스키마 적용 실패(exit $LASTEXITCODE)" }
    Write-Host '    제약·인덱스 적용'
}
finally {
    foreach ($p in $pfs) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
}
Step '완료'
