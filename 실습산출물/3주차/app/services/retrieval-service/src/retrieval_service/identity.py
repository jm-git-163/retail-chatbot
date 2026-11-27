"""Entra ID 토큰 — 키·비밀번호 없이 Azure 서비스를 부른다(W3-P3-01 설계서 §6 ID 설계).

- AKS 파드: 워크로드 ID. 웹훅이 AZURE_CLIENT_ID·AZURE_TENANT_ID·AZURE_FEDERATED_TOKEN_FILE 을 넣어 주므로
  WorkloadIdentityCredential 을 바로 쓴다(DefaultAzureCredential 체인의 IMDS 탐색 지연을 피함).
- 그 밖(개발 PC `az login`, VM·App Service 의 관리 ID): DefaultAzureCredential.
- azure-identity 의 동기 자격 증명을 스레드에서 부른다(aio 판은 aiohttp 가 추가로 필요해 의존성을 늘리지 않음).
토큰은 만료 5분 전까지 재사용한다. 값은 로그·repr 에 남기지 않는다(R-3).
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Callable

SEARCH_SCOPE = "https://search.azure.com/.default"
# 공식 문서는 리소스 https://ossrdbms-aad.database.windows.net 로 표기 — 확인 필요: '/.default' 스코프 문자열 자체는 문서에 그대로 나오지 않음
POSTGRES_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
REFRESH_MARGIN_S = 300


def default_credential() -> Any:
    if os.environ.get("AZURE_FEDERATED_TOKEN_FILE"):
        from azure.identity import WorkloadIdentityCredential

        return WorkloadIdentityCredential()
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(exclude_interactive_browser_credential=True)


class TokenProvider:
    """scope 하나의 액세스 토큰. credential 은 get_token(scope) → (token, expires_on) 를 가진 객체(테스트는 가짜)."""

    def __init__(self, scope: str, credential: Any | None = None, clock: Callable[[], float] = time.time):
        self.scope = scope
        self._cred = credential
        self._clock = clock
        self._token: str | None = None
        self._exp = 0.0
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:  # 토큰 값 비노출
        return f"TokenProvider(scope={self.scope!r})"

    async def get(self) -> str:
        if self._token and self._clock() < self._exp - REFRESH_MARGIN_S:
            return self._token
        async with self._lock:
            if self._token and self._clock() < self._exp - REFRESH_MARGIN_S:
                return self._token
            if self._cred is None:
                self._cred = default_credential()
            t = await asyncio.to_thread(self._cred.get_token, self.scope)
            self._token, self._exp = t.token, float(t.expires_on)
            return self._token
