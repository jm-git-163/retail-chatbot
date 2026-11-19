"""W1-P5-02 통합 테스트 공통 설정.

환경 변수(itlib/env.py REQUIRED)가 하나라도 없으면:
  - 기본: 수집 단계에서 UsageError("필수 환경 변수 누락 …")로 실패한다(종료 코드 4). skip 으로 통과처럼 보이지 않게 한다.
  - IT_ALLOW_SKIP=1: 클러스터가 필요한 테스트를 skip 으로 표시한다(skip 은 PASS 아님).
  - --collect-only: 실패시키지 않고 경고만 낸다(클러스터 없이 수집 건수를 세는 용도).
  - offline 마커만 고른 실행(-m offline)은 환경 변수가 필요 없다.
"""
from __future__ import annotations

import uuid

import httpx
import pytest

from itlib import env as envmod
from itlib.k8s import Kube, utc_now

ALL_ITEMS_KEY = pytest.StashKey[list]()


def _needs_cluster(item: pytest.Item) -> bool:
    return item.get_closest_marker("offline") is None


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(session, config, items):
    # -m 선택 전 전체 목록(오프라인 시나리오 대조 테스트가 쓴다)
    config.stash[ALL_ITEMS_KEY] = list(items)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session):
    config = session.config
    selected = [i for i in session.items if _needs_cluster(i)]
    names = envmod.missing()
    if not selected or not names:
        return
    msg = envmod.missing_message(names)
    if config.option.collectonly:
        tr = config.pluginmanager.get_plugin("terminalreporter")
        if tr:
            tr.write_line("경고(수집만): " + msg.splitlines()[0] + " — 실행하면 수집 단계에서 실패한다.", yellow=True)
        return
    if envmod.allow_skip():
        mark = pytest.mark.skip(reason="IT_ALLOW_SKIP=1 + 환경 변수 누락: " + ", ".join(names))
        for item in selected:
            item.add_marker(mark)
        return
    raise pytest.UsageError(msg)


# ---------------------------------------------------------------- 세션 자원
@pytest.fixture(scope="session")
def env() -> envmod.Env:
    names = envmod.missing()
    if names:  # 수집 단계에서 걸러지지만 직접 호출 대비
        pytest.fail(envmod.missing_message(names), pytrace=False)
    return envmod.Env.load()


@pytest.fixture(scope="session")
def http() -> httpx.Client:
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0), follow_redirects=False) as c:
        yield c


@pytest.fixture(scope="session")
def kube(env) -> Kube:
    k = Kube(env.kubectl, env.kube_context)
    ok, detail = k.reachable()
    if not ok:
        pytest.fail(f"kubectl 로 클러스터에 접근할 수 없음(namespace app): {detail}", pytrace=False)
    return k


@pytest.fixture(scope="session")
def pg(env):
    import psycopg

    conn = psycopg.connect(host=env.pg_host, port=env.pg_port, dbname=env.pg_db, user=env.pg_user,
                           password=env.pg_password, connect_timeout=10, autocommit=True)
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def es(env):
    from elasticsearch import Elasticsearch

    c = Elasticsearch(env.es_url, request_timeout=30)
    yield c
    c.close()


@pytest.fixture(scope="session")
def qdrant(env):
    from qdrant_client import QdrantClient

    c = QdrantClient(url=env.qdrant_url, timeout=30, prefer_grpc=False)
    yield c
    c.close()


@pytest.fixture(scope="session")
def neo4j_driver(env):
    from neo4j import GraphDatabase

    d = GraphDatabase.driver(env.neo4j_uri, auth=(env.neo4j_user, env.neo4j_password))
    yield d
    d.close()


@pytest.fixture(scope="session")
def llm_headers(env) -> dict:
    return {"Authorization": f"Bearer {env.litellm_master_key}"}


@pytest.fixture
def rid(env, request):
    """요청 ID 생성기 — chat/gateway 규칙 [A-Za-z0-9._:-]{1,64} 안. 시나리오 ID 를 앞에 붙인다."""
    def make(tag: str) -> str:
        return f"{tag}-{env.run_ts}-{uuid.uuid4().hex[:6]}"[:64]
    return make


@pytest.fixture
def started_at():
    """로그 조회 시작 시각(UTC)."""
    return utc_now()

