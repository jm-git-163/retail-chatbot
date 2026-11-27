// W3-P6-01 retail-chatbot Azure 환경(운영 구성의 실습 등급 — SLA 없음, 설계서 §8.1) — 설계: P3_설계/W3-P3-01_Azure마이그레이션설계서.md
// 대응: k3d → AKS · Traefik → 앱 라우팅(관리형 NGINX) · 로컬 이미지 → ACR · PostgreSQL 17 → Flexible Server 17(+AGE)
//       ES(nori)+Qdrant → AI Search(Basic, 인덱스 1개) · Neo4j → PostgreSQL AGE · Ollama → Azure OpenAI · .env → Key Vault
// ID 원칙(설계서 §6): 파드 → Azure = 워크로드 ID(서비스마다 사용자 할당 ID 1개 + 페더레이션 자격),
//                    Azure 서비스 → Azure 서비스 = 관리 ID(kubelet → ACR), CI → Azure = GitHub OIDC(별도 스크립트).
//                    키·비밀번호 인증은 끈다(AI Search·Azure OpenAI disableLocalAuth, PostgreSQL 비밀번호 인증 끔).
// 실행은 사람이 승인 후(deploy-azure.ps1). 이 파일은 리소스를 만들기만 하고, 데이터 계정·그래프 권한은 postgres-bootstrap.sql.
targetScope = 'resourceGroup'

@description('리소스 이름 접두사(소문자·숫자 3~10자)')
@minLength(3)
@maxLength(10)
param prefix string = 'retail'
param location string = resourceGroup().location
@description('배포하는 사람(또는 그룹)의 Entra 개체 ID — AKS 관리자·PostgreSQL Entra 관리자·Key Vault 비밀 관리자')
param adminPrincipalId string
@description('위 개체의 표시 이름(PostgreSQL Entra 관리자 역할 이름)')
param adminPrincipalName string
@allowed(['User', 'Group', 'ServicePrincipal'])
param adminPrincipalType string = 'User'
param aksNodeVmSize string = 'Standard_D2as_v5'
@minValue(1)
param aksNodeCount int = 2
@description('PostgreSQL 크기. Azure in Open 구독은 koreacentral 에서 Burstable(B1ms)이 막혀 있음(2026-11-27 배포 1회차 SkuNotAvailable) → 일반 등급 D2ds_v4')
param pgSkuName string = 'Standard_D2ds_v4'
@allowed(['Burstable', 'GeneralPurpose', 'MemoryOptimized'])
param pgTier string = 'GeneralPurpose'
param kubernetesVersion string = '1.33'
param chatModelName string = 'gpt-4.1-mini'     // 확인 필요: 지역별 모델·버전 제공 여부(배포 전 az cognitiveservices model list)
param chatModelVersion string = '2025-04-14'
param embedModelName string = 'text-embedding-3-large'   // dimensions=1024 로 호출(기존 bge-m3 1024차원 유지)
param embedModelVersion string = '1'
@secure()
@description('LiteLLM 내부 마스터 키(서비스 간 호출용). 기본값 = 배포 때 새 GUID — 값은 Key Vault 에만 남는다')
param litellmMasterKey string = 'sk-${newGuid()}'
param tags object = { project: 'retail-chatbot', week: 'w3', owner: adminPrincipalName }
@description('리소스 그룹 월 예산(청구 통화 단위). 50·80·100% 에서 메일 — 과금 차단은 구독의 지출 한도(크레딧)가 하고, 이것은 조기 경보')
param budgetAmount int = 50
@description('예산 경보 받을 메일(배포자). 비우면 예산을 만들지 않음')
param budgetEmail string = ''
@description('예산 시작일(이번 달 1일, 배포 시각 기준)')
param budgetStart string = utcNow('yyyy-MM-01')

var suffix = uniqueString(resourceGroup().id)
var names = {
  law: 'log-${prefix}-${suffix}'
  vnet: 'vnet-${prefix}'
  aks: 'aks-${prefix}'
  acr: toLower('acr${prefix}${suffix}')
  search: 'srch-${prefix}-${suffix}'
  pg: 'psql-${prefix}-${suffix}'
  aoai: 'aoai-${prefix}-${suffix}'
  kv: take('kv-${prefix}-${suffix}', 24)
}
// 파드 ID: 서비스 계정 1개 = 사용자 할당 ID 1개(최소 권한, 설계서 §6.2 표)
var workloads = [
  { key: 'retrieval', ns: 'app', sa: 'retrieval-service' }
  { key: 'ingest', ns: 'app', sa: 'retrieval-ingest' }
  { key: 'chat', ns: 'app', sa: 'chat-service' }
  { key: 'catalog', ns: 'app', sa: 'catalog-service' }
  { key: 'gateway', ns: 'ai', sa: 'ai-gateway' }
]
var role = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchIndexDataContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  kvSecretsOfficer: 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
  aksRbacClusterAdmin: 'b1ff04bb-8a4e-4dc4-8eb5-8693973ce19b'
  networkContributor: '4d97b98b-1d4f-4787-a291-c67834d212e7'
}

// ── 관측 ───────────────────────────────────────────────────────────────────────
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.law
  location: location
  tags: tags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

// ── 네트워크: AKS 서브넷 + PostgreSQL 위임 서브넷(사설 접근) ─────────────────────
resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: names.vnet
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: ['10.40.0.0/16'] }
    subnets: [
      { name: 'snet-aks', properties: { addressPrefix: '10.40.0.0/20' } }
      {
        name: 'snet-pg'
        properties: {
          addressPrefix: '10.40.16.0/24'
          delegations: [{ name: 'pg', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }]
        }
      }
    ]
  }
}

resource pgDns 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: '${names.pg}.private.postgres.database.azure.com'
  location: 'global'
  tags: tags
}

resource pgDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: pgDns
  name: 'link-${names.vnet}'
  location: 'global'
  properties: { registrationEnabled: false, virtualNetwork: { id: vnet.id } }
}

// AKS 컨트롤 플레인 ID(사용자 할당) — 사용자 지정 서브넷(snet-aks)에 LB·NIC 를 붙이려면 그 서브넷의 Network Contributor 가
// 클러스터 생성 '전에' 필요하다. 시스템 할당 ID 는 클러스터와 함께 생겨 미리 권한을 줄 수 없으므로 사용자 할당으로(R1 차단 5)
resource aksSubnet 'Microsoft.Network/virtualNetworks/subnets@2024-05-01' existing = {
  parent: vnet
  name: 'snet-aks'
}

resource aksCpId 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${prefix}-aks-cp'
  location: location
  tags: tags
}

resource aksSubnetRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aksSubnet
  name: guid(aksSubnet.id, aksCpId.id, role.networkContributor)
  properties: {
    principalId: aksCpId.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.networkContributor)
  }
}

// ── 레지스트리 ─────────────────────────────────────────────────────────────────
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.acr
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

// ── AKS: OIDC 발급자 + 워크로드 ID + Key Vault CSI + 앱 라우팅, Entra 인증만(로컬 계정 끔) ─────────
resource aks 'Microsoft.ContainerService/managedClusters@2024-09-01' = {
  name: names.aks
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${aksCpId.id}': {} } }
  sku: { name: 'Base', tier: 'Free' }   // 실습용: SLA 없음. 운영 등급은 설계서 §8.1(Standard 티어)
  properties: {
    kubernetesVersion: kubernetesVersion
    dnsPrefix: '${prefix}-${suffix}'
    disableLocalAccounts: true
    aadProfile: { managed: true, enableAzureRBAC: true }
    oidcIssuerProfile: { enabled: true }
    securityProfile: { workloadIdentity: { enabled: true } }
    ingressProfile: { webAppRouting: { enabled: true } }
    autoUpgradeProfile: { upgradeChannel: 'patch', nodeOSUpgradeChannel: 'NodeImage' }
    networkProfile: { networkPlugin: 'azure', networkPluginMode: 'overlay', podCidr: '192.168.0.0/16', serviceCidr: '10.41.0.0/16', dnsServiceIP: '10.41.0.10' }
    agentPoolProfiles: [
      {
        name: 'system'
        mode: 'System'
        count: aksNodeCount
        vmSize: aksNodeVmSize
        osType: 'Linux'
        osSKU: 'AzureLinux'
        vnetSubnetID: aksSubnet.id
      }
    ]
    addonProfiles: {
      azureKeyvaultSecretsProvider: { enabled: true, config: { enableSecretRotation: 'true', rotationPollInterval: '2m' } }
      omsagent: { enabled: true, config: { logAnalyticsWorkspaceResourceID: law.id } }
    }
  }
  dependsOn: [aksSubnetRole]
}

// kubelet(관리 ID) → ACR pull. 이미지 pull 은 파드가 아니라 노드가 하므로 워크로드 ID 가 아닌 kubelet ID 에 준다
resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, aks.id, role.acrPull)
  properties: {
    principalId: aks.properties.identityProfile.kubeletidentity.objectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.acrPull)
  }
}

resource aksAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aks
  name: guid(aks.id, adminPrincipalId, role.aksRbacClusterAdmin)
  properties: {
    principalId: adminPrincipalId
    principalType: adminPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.aksRbacClusterAdmin)
  }
}

// ── 워크로드 ID: 서비스마다 사용자 할당 ID + 페더레이션 자격(subject = system:serviceaccount:<ns>:<sa>) ──────
resource ids 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for w in workloads: {
  name: 'id-${prefix}-${w.key}'
  location: location
  tags: tags
}]

@batchSize(1) // 같은 ID 아래 페더레이션 자격을 동시에 만들면 실패할 수 있어 순서대로
resource fics 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = [for (w, i) in workloads: {
  parent: ids[i]
  name: 'aks-${w.sa}'
  properties: {
    issuer: aks.properties.oidcIssuerProfile.issuerURL
    subject: 'system:serviceaccount:${w.ns}:${w.sa}'
    audiences: ['api://AzureADTokenExchange']
  }
}]

// ── Azure AI Search: Basic, 키 인증 끔(RBAC 만) ────────────────────────────────
resource search 'Microsoft.Search/searchServices@2024-06-01-preview' = {
  name: names.search
  location: location
  tags: tags
  sku: { name: 'basic' }
  identity: { type: 'SystemAssigned' }
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    disableLocalAuth: true
    publicNetworkAccess: 'enabled'   // 다음 단계: 사설 엔드포인트(설계서 §7.2)
    semanticSearch: 'disabled'
  }
}

resource searchReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, 'retrieval', role.searchIndexDataReader)
  properties: { principalId: ids[0].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataReader) }
}
resource searchIngestData 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, 'ingest', role.searchIndexDataContributor)
  properties: { principalId: ids[1].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataContributor) }
}
// 인덱스·동의어 맵(스키마)은 배포자가 만든다 — 파드(색인 Job)에는 서비스 설정 권한을 주지 않는다(R1: 권한 상승 경로 제거)
resource searchAdminSchema 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, adminPrincipalId, role.searchServiceContributor)
  properties: { principalId: adminPrincipalId, principalType: adminPrincipalType, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchServiceContributor) }
}
resource searchAdminData 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, adminPrincipalId, role.searchIndexDataContributor)
  properties: { principalId: adminPrincipalId, principalType: adminPrincipalType, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataContributor) }
}

// ── PostgreSQL Flexible Server 17: 사설 접근, Entra 인증만, AGE 허용·사전 로드 ─────────────
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: names.pg
  location: location
  tags: tags
  sku: { name: pgSkuName, tier: pgTier }
  properties: {
    version: '17'
    storage: { storageSizeGB: 32, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: {
      delegatedSubnetResourceId: '${vnet.id}/subnets/snet-pg'
      privateDnsZoneArmResourceId: pgDns.id
      publicNetworkAccess: 'Disabled'
    }
    authConfig: { activeDirectoryAuth: 'Enabled', passwordAuth: 'Disabled', tenantId: subscription().tenantId }
  }
  dependsOn: [pgDnsLink]
}

resource pgAdmin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = {
  parent: pg
  name: adminPrincipalId
  properties: { principalName: adminPrincipalName, principalType: adminPrincipalType, tenantId: subscription().tenantId }
}

resource pgExt 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'AGE', source: 'user-override' }
  dependsOn: [pgAdmin]
}

// shared_preload_libraries 는 덮어쓰지 않도록 deploy-azure.ps1 3단계가 기존 값에 age 를 덧붙이고 재시작한다(R2)

// 데이터베이스 retail 은 postgres-bootstrap.sql 이 Entra 관리자 소유로 만든다(관리자가 GRANT 를 줄 수 있게, R1)

// ── Azure OpenAI: 키 인증 끔, 모델 배포 2개(별칭은 LiteLLM 이 유지) ─────────────────
resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: names.aoai
  location: location
  tags: tags
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: { customSubDomainName: names.aoai, disableLocalAuth: true, publicNetworkAccess: 'Enabled' }
}

resource chatDeploy 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'chat'
  sku: { name: 'GlobalStandard', capacity: 30 }
  properties: { model: { format: 'OpenAI', name: chatModelName, version: chatModelVersion } }
}

resource embedDeploy 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'embed'
  sku: { name: 'Standard', capacity: 30 }
  properties: { model: { format: 'OpenAI', name: embedModelName, version: embedModelVersion } }
  dependsOn: [chatDeploy]
}

resource aoaiGateway 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aoai
  name: guid(aoai.id, 'gateway', role.openAiUser)
  properties: { principalId: ids[4].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.openAiUser) }
}

// ── Key Vault(RBAC): 남는 비밀은 LiteLLM 내부 마스터 키 1개 ───────────────────────
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: names.kv
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
  }
}

resource kvSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'LITELLM-MASTER-KEY'
  properties: { value: litellmMasterKey }
}

// CSI 드라이버로 Key Vault 를 '마운트'하는 파드의 ID 만(retrieval = app 네임스페이스, gateway = ai 네임스페이스).
// chat·ingest 는 동기화된 K8s Secret 을 읽을 뿐 Key Vault 에 직접 가지 않는다(R1: 불필요 권한 제거)
resource kvReaders 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for i in [0, 4]: {
  scope: kv
  name: guid(kv.id, workloads[i].key, role.kvSecretsUser)
  properties: { principalId: ids[i].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.kvSecretsUser) }
}]

resource kvAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, adminPrincipalId, role.kvSecretsOfficer)
  properties: { principalId: adminPrincipalId, principalType: adminPrincipalType, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.kvSecretsOfficer) }
}

// ── 예산 경보(리소스 그룹 범위, 월). 50·80·100%(실제)와 100%(예측) 메일 ─────────────────
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = if (!empty(budgetEmail)) {
  name: 'budget-${prefix}'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStart }
    notifications: {
      actual50: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 50, thresholdType: 'Actual', contactEmails: [budgetEmail] }
      actual80: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 80, thresholdType: 'Actual', contactEmails: [budgetEmail] }
      actual100: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 100, thresholdType: 'Actual', contactEmails: [budgetEmail] }
      forecast100: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 100, thresholdType: 'Forecasted', contactEmails: [budgetEmail] }
    }
  }
}

// ── 출력: 오버레이 렌더러(render_overlay.py)가 읽는다. 비밀 값은 출력하지 않는다 ──────────
output aksName string = aks.name
output acrLoginServer string = acr.properties.loginServer
output searchEndpoint string = 'https://${search.name}.search.windows.net'
output pgHost string = pg.properties.fullyQualifiedDomainName
output pgName string = pg.name
output aoaiEndpoint string = aoai.properties.endpoint
output keyVaultName string = kv.name
output tenantId string = subscription().tenantId
output oidcIssuer string = aks.properties.oidcIssuerProfile.issuerURL
output identities object = {
  retrieval: { clientId: ids[0].properties.clientId, principalId: ids[0].properties.principalId, name: ids[0].name }
  ingest: { clientId: ids[1].properties.clientId, principalId: ids[1].properties.principalId, name: ids[1].name }
  chat: { clientId: ids[2].properties.clientId, principalId: ids[2].properties.principalId, name: ids[2].name }
  catalog: { clientId: ids[3].properties.clientId, principalId: ids[3].properties.principalId, name: ids[3].name }
  gateway: { clientId: ids[4].properties.clientId, principalId: ids[4].properties.principalId, name: ids[4].name }
}
