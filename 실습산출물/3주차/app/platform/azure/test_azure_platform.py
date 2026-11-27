"""W3-P7-01 Azure 플랫폼 정적 검증 — Bicep·오버레이·LiteLLM 설정이 설계서(§3 대응표·§6 ID 설계)를 지키는지.

실행: uv run --project app/services/retrieval-service pytest app/platform/azure/test_azure_platform.py
- 오버레이: 표본 출력(fixtures/outputs.sample.json)으로 렌더 → `kubectl kustomize`(있을 때) → 렌더 결과를 검사.
- Bicep: 컴파일러 없이 텍스트로 확인할 수 있는 규칙만(키 인증 끔·비밀번호 인증 끔·서비스 계정 ↔ 페더레이션 subject).
  `bicep build`/what-if 는 Azure CLI 가 있는 곳에서(W3-P8-01 미실행 항목).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
OVERLAY = APP / "platform" / "k8s" / "overlays" / "azure"
BICEP = (HERE / "main.bicep").read_text(encoding="utf-8")
SAMPLE = json.loads((HERE / "fixtures" / "outputs.sample.json").read_text(encoding="utf-8"))

import sys  # noqa: E402

sys.path.insert(0, str(HERE))
from render_overlay import render, values  # noqa: E402


@pytest.fixture(scope="module")
def rendered():
    out = OVERLAY / "generated"
    render(SAMPLE, "abc1234", out)
    kubectl = shutil.which("kubectl")
    if not kubectl:
        pytest.skip("kubectl 없음")
    r = subprocess.run([kubectl, "kustomize", str(out)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[:2000]
    docs = [d for d in yaml.safe_load_all(r.stdout) if d]
    return {(d["kind"], d["metadata"].get("namespace"), d["metadata"]["name"]): d for d in docs}


def pods(rendered):
    for (kind, ns, name), d in rendered.items():
        if kind in ("Deployment", "StatefulSet", "Job"):
            yield kind, ns, name, d["spec"]["template"]


def test_data_tier_removed(rendered):
    kinds = {(k, n) for k, _, n in rendered}
    for name in ("elasticsearch", "qdrant", "neo4j", "postgres"):
        assert ("StatefulSet", name) not in kinds and ("Service", name) not in kinds
    assert ("Namespace", "data") not in kinds and ("Job", "seed-ingest") not in kinds
    assert ("Job", "retrieval-ingest") in kinds


def test_all_images_come_from_acr_with_fixed_tag(rendered):
    for kind, ns, name, t in pods(rendered):
        for c in t["spec"]["containers"]:
            img = c["image"]
            if c["name"] == "litellm":
                assert re.fullmatch(r"ghcr\.io/berriai/litellm:v\d+\.\d+\.\d+", img)  # R-1 고정 태그(외부 이미지)
            else:
                assert img.startswith("acrretailsample.azurecr.io/retail/") and img.endswith(":abc1234"), img


def test_no_password_env_and_secrets_only_litellm_key(rendered):
    for kind, ns, name, t in pods(rendered):
        for c in t["spec"]["containers"]:
            for e in c.get("env", []):
                assert "PASSWORD" not in e["name"], (name, e["name"])
                ref = (e.get("valueFrom") or {}).get("secretKeyRef")
                if ref:
                    assert ref == {"name": "retail-secrets", "key": "LITELLM_MASTER_KEY"}, (name, ref)


def test_workload_identity_wiring(rendered):
    sas = {(ns, n): d for (k, ns, n), d in rendered.items() if k == "ServiceAccount"}
    ids = values(SAMPLE, "x")
    expect = {("app", "retrieval-service"): "RETRIEVAL", ("app", "retrieval-ingest"): "INGEST", ("app", "chat-service"): "CHAT",
              ("app", "catalog-service"): "CATALOG", ("ai", "ai-gateway"): "GATEWAY"}
    assert set(sas) == set(expect)
    for key, who in expect.items():
        assert sas[key]["metadata"]["annotations"]["azure.workload.identity/client-id"] == ids[f"{who}_CLIENT_ID"]
    used = set()
    for kind, ns, name, t in pods(rendered):
        sa = t["spec"].get("serviceAccountName")
        wi = (t["metadata"].get("labels") or {}).get("azure.workload.identity/use") == "true"
        assert wi == (sa is not None), name  # 레이블과 서비스 계정은 함께
        if sa:
            assert (ns, sa) in sas, name
            used.add((ns, sa))
    assert used == set(expect)


def test_retrieval_and_ingest_env(rendered):
    env = lambda name: {e["name"]: e.get("value") for e in  # noqa: E731
                        next(t for k, ns, n, t in pods(rendered) if n == name)["spec"]["containers"][0]["env"]}
    r, j = env("retrieval-service"), env("retrieval-ingest")
    for e in (r, j):
        assert e["SEARCH_BACKEND"] == "azure" and e["GRAPH_BACKEND"] == "age" and e["PG_AUTH"] == "entra"
        assert e["PGSSLMODE"] == "require" and e["AZURE_SEARCH_ENDPOINT"].startswith("https://")
    assert r["INGEST_ENABLED"] == "false" and r["HYBRID_MODE"] == "native"
    assert r["AZURE_SEARCH_MANAGE_SCHEMA"] == j["AZURE_SEARCH_MANAGE_SCHEMA"] == "false"
    assert j["AGE_READER_ROLE"] == "id-retail-retrieval" and "AGE_READER_ROLE" not in r
    assert r["PGUSER"] == "id-retail-retrieval" and j["PGUSER"] == "id-retail-ingest"
    for svc, user in (("chat-service", "id-retail-chat"), ("catalog-service", "id-retail-catalog")):
        e = env(svc)
        assert e["DB_USER"] == user and "authenticationPluginClassName=com.azure.identity.extensions.jdbc.postgresql." in e["DB_URL"]
        assert "sslmode=require" in e["DB_URL"]


def test_ingress_uses_app_routing(rendered):
    ing = rendered[("Ingress", "app", "retail")]
    assert ing["spec"]["ingressClassName"] == "webapprouting.kubernetes.azure.com"


def test_litellm_azure_config(rendered):
    cm = rendered[("ConfigMap", "ai", "litellm-config")]
    cfg = yaml.safe_load(cm["data"]["config.yaml"])
    names = {m["model_name"]: m["litellm_params"] for m in cfg["model_list"]}
    assert set(names) == {"chat-small", "chat-large", "embed"}  # 별칭 유지 → 앱 설정 변경 없음
    assert all(p["model"].startswith("azure/") and "api_key" not in p for p in names.values())
    assert names["embed"]["dimensions"] == 1024
    assert cfg["litellm_settings"]["enable_azure_ad_token_refresh"] is True
    assert "ollama" not in cm["data"]["config.yaml"].split("model_list")[1]


def test_secret_provider_classes(rendered):
    spcs = {ns: d for (k, ns, n), d in rendered.items() if k == "SecretProviderClass"}
    assert set(spcs) == {"app", "ai"}
    assert spcs["app"]["spec"]["parameters"]["clientID"] == values(SAMPLE, "x")["RETRIEVAL_CLIENT_ID"]
    assert spcs["ai"]["spec"]["parameters"]["clientID"] == values(SAMPLE, "x")["GATEWAY_CLIENT_ID"]
    for d in spcs.values():
        assert d["spec"]["secretObjects"][0]["secretName"] == "retail-secrets"


# ── Bicep 정적 규칙 ──────────────────────────────────────────────────────────

def test_bicep_disables_key_and_password_auth():
    assert BICEP.count("disableLocalAuth: true") == 2          # AI Search · Azure OpenAI
    assert "passwordAuth: 'Disabled'" in BICEP and "activeDirectoryAuth: 'Enabled'" in BICEP
    assert "adminUserEnabled: false" in BICEP and "disableLocalAccounts: true" in BICEP
    assert "workloadIdentity: { enabled: true }" in BICEP and "oidcIssuerProfile: { enabled: true }" in BICEP
    assert "publicNetworkAccess: 'Disabled'" in BICEP         # PostgreSQL 사설 접근
    assert not re.search(r"administratorLoginPassword|listKeys\(|adminKey", BICEP)


def test_bicep_federated_subjects_match_service_accounts():
    ws = re.findall(r"\{ key: '(\w+)', ns: '(\w+)', sa: '([\w-]+)' \}", BICEP)
    assert len(ws) == 5
    sa_tmpl = list(yaml.safe_load_all((OVERLAY / "templates" / "serviceaccounts.yaml").read_text(encoding="utf-8")))
    assert {(ns, sa) for _, ns, sa in ws} == {(d["metadata"]["namespace"], d["metadata"]["name"]) for d in sa_tmpl}
    assert "subject: 'system:serviceaccount:${w.ns}:${w.sa}'" in BICEP
    assert "audiences: ['api://AzureADTokenExchange']" in BICEP


def block(name: str) -> str:
    m = re.search(rf"^resource {name} .*?^}}", BICEP, re.S | re.M)
    assert m, name
    return m.group(0)


def test_bicep_least_privilege_roles():
    # 질의 ID = 읽기, 색인 ID = 쓰기 + 스키마, 게이트웨이 = OpenAI User, kubelet = AcrPull
    for res, idx, r in (("searchReader", 0, "searchIndexDataReader"), ("searchIngestData", 1, "searchIndexDataContributor"),
                        ("aoaiGateway", 4, "openAiUser")):
        b = block(res)
        assert f"principalId: ids[{idx}].properties.principalId" in b and f"role.{r})" in b, res
    assert "kubeletidentity.objectId" in block("acrPull") and "role.acrPull" in block("acrPull")
    # 질의 ID(ids[0])에는 어떤 쓰기 역할도 없다
    for res in ("searchIngestData", "aoaiGateway"):
        assert "ids[0]" not in block(res)
    # 파드 ID 어디에도 검색 서비스 설정 권한(Search Service Contributor)이 없다 — 스키마는 배포자만(R1)
    svc_contrib = [m.group(0) for m in re.finditer(r"^resource \w+ 'Microsoft.Authorization/roleAssignments.*?^}", BICEP, re.S | re.M)
                   if "role.searchServiceContributor" in m.group(0)]
    assert svc_contrib and all("adminPrincipalId" in b and "ids[" not in b for b in svc_contrib)
    assert "[0, 4]" in block("kvReaders")  # CSI 로 Key Vault 를 마운트하는 파드(retrieval·gateway)만


def test_bicep_aks_subnet_permission_before_cluster():
    """사용자 지정 서브넷: 컨트롤 플레인 ID 에 Network Contributor 를 클러스터 생성 '전에'(R1 차단 5)."""
    b = block("aksSubnetRole")
    assert "scope: aksSubnet" in b and "aksCpId.properties.principalId" in b and "role.networkContributor" in b
    aks = block("aks")
    assert "type: 'UserAssigned'" in aks and "aksCpId.id" in aks and "dependsOn: [aksSubnetRole]" in aks
    assert "4d97b98b-1d4f-4787-a291-c67834d212e7" in BICEP


def test_bicep_budget_and_no_db_resource():
    b = block("budget")
    assert "if (!empty(budgetEmail))" in b and all(f"threshold: {n}" in b for n in (50, 80, 100))
    assert "thresholdType: 'Forecasted'" in b
    assert "flexibleServers/databases" not in BICEP  # DB 는 관리자 소유로 bootstrap 이 만든다


def test_bicep_age_and_versions():
    assert "version: '17'" in BICEP                            # 로컬 postgres:17.2 와 같은 주 버전(AGE 1.7.1 지원)
    assert "name: 'azure.extensions'" in BICEP and "value: 'AGE'" in BICEP
    assert "shared_preload_libraries" not in re.sub(r"//.*", "", BICEP)  # 덮어쓰지 않는다(R2) — 스크립트가 기존 값 + age
    ps = (HERE / "deploy-azure.ps1").read_text(encoding="utf-8-sig")
    assert "parameter show" in ps and "-notcontains 'age'" in ps and "parameter set" in ps
    assert re.search(r"embedModelName string = 'text-embedding-3-large'", BICEP)
