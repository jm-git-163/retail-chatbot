"""환경 변수 — app/scripts/test-all.ps1 이 port-forward 를 연 뒤 자식 프로세스에만 넘긴다.

필수 변수가 하나라도 없으면 conftest 가 수집 단계에서 실패시킨다(IT_ALLOW_SKIP=1 일 때만 skip).
비밀(IT_PG_PASSWORD·IT_NEO4J_PASSWORD·IT_LITELLM_MASTER_KEY)은 repr·오류 메시지에 값을 넣지 않는다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# 이름 → 설명. 순서 = 오류 메시지 순서
REQUIRED: dict[str, str] = {
    "IT_PG_DSN_HOST": "PostgreSQL 호스트(port-forward, 예 127.0.0.1)",
    "IT_PG_PORT": "PostgreSQL 포트(test-all: 25432)",
    "IT_PG_DB": "DB 이름(retail)",
    "IT_PG_USER": "DB 사용자(Secret POSTGRES_USER)",
    "IT_PG_PASSWORD": "DB 비밀번호(Secret POSTGRES_PASSWORD)",
    "IT_ES_URL": "Elasticsearch URL(test-all: http://127.0.0.1:29200)",
    "IT_QDRANT_URL": "Qdrant URL(test-all: http://127.0.0.1:26333)",
    "IT_NEO4J_URI": "Neo4j bolt URI(test-all: bolt://127.0.0.1:27687)",
    "IT_NEO4J_USER": "Neo4j 사용자",
    "IT_NEO4J_PASSWORD": "Neo4j 비밀번호(Secret NEO4J_PASSWORD)",
    "IT_AI_GATEWAY_URL": "ai-gateway(LiteLLM) URL(test-all: http://127.0.0.1:24000)",
    "IT_LITELLM_MASTER_KEY": "LiteLLM master key(Secret LITELLM_MASTER_KEY)",
    "IT_RUN_TS": "실행 시각 YYMMDDhhmm(R-5)",
    "IT_API_GATEWAY_URL": "api-gateway URL(test-all: http://127.0.0.1:28080)",
    "IT_CHAT_URL": "chat-service URL(test-all: http://127.0.0.1:28081)",
    "IT_CATALOG_URL": "catalog-service URL(test-all: http://127.0.0.1:28082)",
    "IT_ORCHESTRATOR_URL": "agent-orchestrator URL(test-all: http://127.0.0.1:28090)",
    "IT_RETRIEVAL_URL": "retrieval-service URL(test-all: http://127.0.0.1:28091)",
}
SECRETS = frozenset({"IT_PG_PASSWORD", "IT_NEO4J_PASSWORD", "IT_LITELLM_MASTER_KEY"})


def missing() -> list[str]:
    return [k for k in REQUIRED if not os.environ.get(k, "").strip()]


def allow_skip() -> bool:
    return os.environ.get("IT_ALLOW_SKIP", "").strip() == "1"


def missing_message(names: list[str]) -> str:
    lines = [f"필수 환경 변수 누락 {len(names)}개 — 통합 테스트는 실제 클러스터(port-forward)가 있어야 한다.",
             "app/scripts/test-all.ps1 로 실행하라(Secret 에서 자격 증명을 읽어 자식 프로세스에만 넘긴다).",
             "클러스터 없이 skip 으로 돌리려면 IT_ALLOW_SKIP=1 (skip 은 PASS 가 아니다, R-6)."]
    lines += [f"  - {n}: {REQUIRED[n]}" for n in names]
    return "\n".join(lines)


@dataclass(frozen=True)
class Env:
    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str = field(repr=False)
    es_url: str = ""
    qdrant_url: str = ""
    neo4j_uri: str = ""
    neo4j_user: str = ""
    neo4j_password: str = field(default="", repr=False)
    ai_gateway_url: str = ""
    litellm_master_key: str = field(default="", repr=False)
    run_ts: str = ""
    api_gateway_url: str = ""
    chat_url: str = ""
    catalog_url: str = ""
    orchestrator_url: str = ""
    retrieval_url: str = ""
    kubectl: str = "kubectl"
    kube_context: str = ""
    k3d_cluster: str = ""
    golden_set: str = ""
    hw_profile: str = ""
    stub_image: str = "retail/agent-orchestrator:0.1.0"

    @classmethod
    def load(cls) -> "Env":
        g = lambda k, d="": os.environ.get(k, d).strip()  # noqa: E731
        return cls(
            pg_host=g("IT_PG_DSN_HOST"), pg_port=int(g("IT_PG_PORT", "0") or 0), pg_db=g("IT_PG_DB"),
            pg_user=g("IT_PG_USER"), pg_password=g("IT_PG_PASSWORD"),
            es_url=g("IT_ES_URL").rstrip("/"), qdrant_url=g("IT_QDRANT_URL").rstrip("/"),
            neo4j_uri=g("IT_NEO4J_URI"), neo4j_user=g("IT_NEO4J_USER"), neo4j_password=g("IT_NEO4J_PASSWORD"),
            ai_gateway_url=g("IT_AI_GATEWAY_URL").rstrip("/"), litellm_master_key=g("IT_LITELLM_MASTER_KEY"),
            run_ts=g("IT_RUN_TS"),
            api_gateway_url=g("IT_API_GATEWAY_URL").rstrip("/"), chat_url=g("IT_CHAT_URL").rstrip("/"),
            catalog_url=g("IT_CATALOG_URL").rstrip("/"), orchestrator_url=g("IT_ORCHESTRATOR_URL").rstrip("/"),
            retrieval_url=g("IT_RETRIEVAL_URL").rstrip("/"),
            kubectl=g("IT_KUBECTL", "kubectl") or "kubectl", kube_context=g("IT_KUBE_CONTEXT"),
            k3d_cluster=g("IT_K3D_CLUSTER"), golden_set=g("IT_GOLDEN_SET"), hw_profile=g("IT_HW_PROFILE").lower(),
            stub_image=g("IT_STUB_IMAGE", "retail/agent-orchestrator:0.1.0") or "retail/agent-orchestrator:0.1.0",
        )
