# W1-P7-01 접속 정보 표 — 외부 주소(Ingress)와 port-forward 안내를 출력하고, 각 주소의 현재 응답 코드를 함께 보여 준다.
# 사용: pwsh -File app/scripts/urls.ps1   (Windows PowerShell 5.1 에서도 동작)
# 비밀 값은 출력하지 않는다(R-3). AI Gateway UI 로그인 키는 Secret retail-secrets 의 LITELLM_MASTER_KEY 이름만 안내한다.
[CmdletBinding()]
param([string]$Base = 'http://localhost:8080')

function Get-Code([string]$Url) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5 -Method Get
        return [int]$r.StatusCode
    } catch {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return '연결 안 됨'
    }
}

$rows = @(
    [pscustomobject]@{ 구분 = '웹'; 주소 = "$Base"; 접근 = 'Ingress'; 확인 = (Get-Code "$Base/") },
    [pscustomobject]@{ 구분 = '채팅 API(SSE, POST)'; 주소 = "$Base/api/chat/stream"; 접근 = 'Ingress'; 확인 = 'POST 전용 — 스모크로 확인' },
    [pscustomobject]@{ 구분 = '카탈로그 API'; 주소 = "$Base/api/catalog/products"; 접근 = 'Ingress'; 확인 = (Get-Code "$Base/api/catalog/products?size=1") },
    [pscustomobject]@{ 구분 = 'AI Gateway UI'; 주소 = 'http://localhost:4000/ui'; 접근 = 'kubectl -n ai port-forward svc/ai-gateway 4000:4000'; 확인 = '로그인 키: Secret retail-secrets/LITELLM_MASTER_KEY' },
    [pscustomobject]@{ 구분 = 'Neo4j Browser'; 주소 = 'http://localhost:7474'; 접근 = 'kubectl -n data port-forward svc/neo4j 7474:7474 7687:7687'; 확인 = '사용자 neo4j / Secret NEO4J_PASSWORD' },
    [pscustomobject]@{ 구분 = 'Elasticsearch'; 주소 = 'http://localhost:9200'; 접근 = 'kubectl -n data port-forward svc/elasticsearch 9200:9200'; 확인 = '보안 끔(로컬 전용)' },
    [pscustomobject]@{ 구분 = 'Qdrant 대시보드'; 주소 = 'http://localhost:6333/dashboard'; 접근 = 'kubectl -n data port-forward svc/qdrant 6333:6333'; 확인 = '-' }
)
# 콘솔 폭이 좁아도 '확인' 열이 잘리지 않게 넓은 폭으로 문자열화한다
$rows | Format-Table -AutoSize -Wrap | Out-String -Width 300
