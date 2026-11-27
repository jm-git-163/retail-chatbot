# W3-P7-01 Azure 정리 — 실습이 끝나면 바로(늦어도 1주 안) 실행해 요금이 더 나가지 않게 한다. 사람이 실행한다.
# 사용: powershell -ExecutionPolicy Bypass -File app/platform/azure/teardown-azure.ps1 -ResourceGroup rg-retail-w3 [-Check]
#   -Check: 남은 리소스·예상 과금 대상만 보여 주고 지우지 않는다.
# 지우는 것: 리소스 그룹 통째(AKS·노드 RG(MC_*) 는 AKS 삭제 때 함께 사라짐, ACR·AI Search·PostgreSQL·OpenAI·Key Vault·ID).
# 남는 것(확인): Key Vault·Azure OpenAI 는 일시 삭제(soft delete) 상태로 남는다 → 과금은 없지만 같은 이름 재사용을 막으므로 purge.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$ResourceGroup, [switch]$Check)
$ErrorActionPreference = 'Stop'
$res = az resource list -g $ResourceGroup --query '[].{type:type, name:name}' -o json | ConvertFrom-Json
$res | Format-Table -AutoSize | Out-String | Write-Host
$kv = ($res | Where-Object type -eq 'Microsoft.KeyVault/vaults').name
$aoai = ($res | Where-Object type -eq 'Microsoft.CognitiveServices/accounts').name
$loc = az group show -n $ResourceGroup --query location -o tsv
if ($Check) { Write-Host "삭제 대상 $($res.Count)개(-Check 라 지우지 않음)"; return }
$ans = Read-Host "리소스 그룹 $ResourceGroup 과 리소스 $($res.Count)개를 지웁니다. 'delete' 를 입력하세요"
if ($ans -ne 'delete') { Write-Host '취소'; return }
az group delete -n $ResourceGroup --yes
if ($LASTEXITCODE -ne 0) { throw '삭제 실패' }
# purge 실패(이미 지워짐 등)는 무시 — PS 5.1 은 stderr 리디렉션을 예외로 바꾸므로 2>$null 대신 오류 동작만 낮춘다(R2)
$ErrorActionPreference = 'Continue'
foreach ($k in $kv) { az keyvault purge -n $k -l $loc -o none }
foreach ($a in $aoai) { az cognitiveservices account purge -g $ResourceGroup -n $a -l $loc -o none }
$ErrorActionPreference = 'Stop'
Write-Host '삭제 완료. 2~3일 뒤 비용 분석에서 이 리소스 그룹 요금이 0인지 다시 확인하세요.'
