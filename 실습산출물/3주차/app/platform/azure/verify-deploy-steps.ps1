# W3-P8-01 배포 부품 리허설 — deploy-lib.ps1 의 6단계(DB 첫 설정)·10단계(스모크)를 로컬 k3d 에서 실제로 돌린다(과금 0).
# 사용(산출물 루트에서): powershell -ExecutionPolicy Bypass -File app/platform/azure/verify-deploy-steps.ps1
# 안전: 현재 kubectl 컨텍스트가 k3d-* 가 아니면 멈춘다(AKS 등 실제 클러스터에서 돌지 않게). ops·probe 네임스페이스만 쓰고 끝나면 지운다.
# 확인: ① 경로 인자가 쪼개지지 않음 ② 토큰이 명령줄 인자가 아닌 파일로 가고, 끝나면 파일·Secret 이 남지 않음
#       ③ ConfigMap 내용 = postgres-bootstrap.sql(바이트 동일) ④ Job 매니페스트가 API 서버 검증(--dry-run=server) 통과
#       ⑤ 프로브가 표준 입력으로 파드에 들어가 한글 질의가 그대로 서버에 도착(왕복) ⑥ pass 판정
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false); $OutputEncoding = $utf8; [Console]::OutputEncoding = $utf8
$Here = $PSScriptRoot
. (Join-Path $Here 'deploy-lib.ps1')
$Root = (Resolve-Path (Join-Path $Here '..\..\..')).Path
$RunTs = Get-Date -Format 'yyMMddHHmm'
$Ev = Join-Path $Root 'P8_검증\evidence'
$Log = Join-Path $Ev "W3-P8-01_deploy_steps_$RunTs.txt"
$Tmp = Join-Path $env:TEMP "retail-verify-$RunTs"; New-Item -ItemType Directory -Force $Tmp | Out-Null
$results = New-Object System.Collections.Generic.List[string]
function Check($name, [bool]$ok, $detail = '') { $line = ('{0} | {1} | {2}' -f ($(if ($ok) { 'PASS' } else { 'FAIL' })), $name, $detail); $results.Add($line); Write-Host $line }

$ctx = (kubectl config current-context).Trim()
if ($ctx -notlike 'k3d-*') { throw "현재 컨텍스트($ctx)가 로컬 k3d 가 아닙니다 — 멈춤" }
foreach ($ns in 'ops', 'probe') {   # 지난 실행의 네임스페이스가 지워지는 중이면 끝날 때까지 기다린다
    if (@(kubectl get namespace -o name) -contains "namespace/$ns") { kubectl wait --for=delete "namespace/$ns" --timeout=180s | Out-Null }
}
$results.Add("context=$ctx  powershell=$($PSVersionTable.PSVersion)  kubectl=$((kubectl version --client -o json | ConvertFrom-Json).clientVersion.gitVersion)")

# ── 6단계 ──
$ids = [pscustomobject]@{
    retrieval = [pscustomobject]@{ name = 'id-retail-retrieval'; principalId = '00000000-0000-0000-0000-00000000000a' }
    ingest    = [pscustomobject]@{ name = 'id-retail-ingest'; principalId = '00000000-0000-0000-0000-00000000000b' }
    chat      = [pscustomobject]@{ name = 'id-retail-chat'; principalId = '00000000-0000-0000-0000-00000000000c' }
    catalog   = [pscustomobject]@{ name = 'id-retail-catalog'; principalId = '00000000-0000-0000-0000-00000000000d' }
}
$sql = Join-Path $Here 'postgres-bootstrap.sql'   # 경로에 한글('실습산출물')이 들어 있다 — 쪼개짐·인코딩 시험
$r = Invoke-PgBootstrap -Identities $ids -PgHost 'psql-sample.postgres.database.azure.com' -AdminUpn 'admin@example.com' `
    -SqlPath $sql -TmpDir $Tmp -EvDir $Tmp -GetToken { 'dry-run-token-not-a-secret' } -ServerDryRun
Check '6단계: Secret·ConfigMap 생성 + Job --dry-run=server' ($r -eq 'dry-run') "결과=$r"
Check '6단계: 토큰 임시 파일이 남지 않음' (-not (Test-Path (Join-Path $Tmp 'pg.env')))
$secrets = @(kubectl -n ops get secrets -o name)   # 오류 출력 없이 목록으로 확인(PS 5.1 은 stderr 를 예외로 바꿈)
Check '6단계: 끝난 뒤 토큰 Secret 이 클러스터에 남지 않음' (-not ($secrets -match 'pg-admin-token')) ("ops secrets: {0}" -f ($secrets -join ','))
$cm = kubectl -n ops get configmap pg-bootstrap-sql -o jsonpath='{.data.bootstrap\.sql}'
$want = [System.IO.File]::ReadAllText($sql, $utf8)
Check '6단계: ConfigMap 내용 = postgres-bootstrap.sql' (($cm -join "`n").Trim() -eq $want.Trim()) ("{0} chars" -f $want.Length)
$job = Get-Content -Raw -Encoding UTF8 (Join-Path $Tmp 'pg-bootstrap.yaml')
Check '6단계: Job 인자 = psql -v 8개 + -f' (([regex]::Matches($job, "- -v")).Count -eq 8 -and $job -match "- /sql/bootstrap.sql")

# ── 10단계: 가짜 retrieval(받은 질의를 그대로 돌려줌)에 프로브 왕복 ──
$fake = @'
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def _send(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self._send({"status": "ok", "elasticsearch": "ok", "qdrant": "ok", "neo4j": "ok"})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/search/hybrid":
            self._send({"hits": [{"chunk_id": body["query"]}], "degraded": False})
        else:
            self._send({"entities": [], "template": "none", "facts": [{"subject": body["query"]}]})
HTTPServer(("127.0.0.1", 8091), H).serve_forever()
'@
$fakeFile = Join-Path $Tmp 'fake_server.py'; Write-Utf8 $fakeFile $fake
Native { kubectl create namespace probe --dry-run=client -o yaml | kubectl apply -f - }
Native { kubectl -n probe create configmap fake-server "--from-file=fake_server.py=$fakeFile" --dry-run=client -o yaml | kubectl apply -f - }
$dep = @'
apiVersion: apps/v1
kind: Deployment
metadata: { name: fake-retrieval, namespace: probe }
spec:
  replicas: 1
  selector: { matchLabels: { app: fake-retrieval } }
  template:
    metadata: { labels: { app: fake-retrieval } }
    spec:
      containers:
        - name: py
          image: retail/retrieval-service:0.1.0
          imagePullPolicy: IfNotPresent
          command: [python, /fake/fake_server.py]
          volumeMounts: [{ name: f, mountPath: /fake }]
      volumes: [{ name: f, configMap: { name: fake-server } }]
'@
$depFile = Join-Path $Tmp 'fake.yaml'; Write-Utf8 $depFile $dep
try {
    Native { kubectl apply -f $depFile }
    Native { kubectl -n probe rollout status deploy/fake-retrieval --timeout=180s }
    Start-Sleep -Seconds 2
    $out = Join-Path $Tmp 'live_check.json'
    $last = Invoke-SmokeProbe -ProbePath (Join-Path $Here 'smoke_probe.py') -OutFile $out -Namespace probe -Target deploy/fake-retrieval
    Check '10단계: 프로브 표준 입력 실행 + pass 판정' ([bool]$last.pass) ("hits={0} facts={1}" -f $last.hybrid_hits, $last.graph_facts)
    Check '10단계: 한글 질의 왕복(서버가 받은 값 = 원문)' ($last.top_hit -eq '온라인에서 산 걸 매장에서 반품') "top_hit=$($last.top_hit)"
} finally {
    kubectl delete namespace probe ops --ignore-not-found --wait=true --timeout=180s | Out-Null
    Remove-Item $Tmp -Recurse -Force -ErrorAction SilentlyContinue
}
$results | Out-File -Encoding utf8 $Log
$fail = @($results | Where-Object { $_ -like 'FAIL*' }).Count
Write-Host "결과 $Log  (FAIL $fail)"
if ($fail) { exit 1 }
