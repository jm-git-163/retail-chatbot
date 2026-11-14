# W1-P4-04 agent-orchestrator 이미지
# 빌드 컨텍스트 = 실습산출물/1주차/app:
#   docker build -f services/agent-orchestrator/Dockerfile -t retail/agent-orchestrator:0.1.0 .
# 제외 목록은 같은 폴더의 Dockerfile.dockerignore(BuildKit)가 맡는다.
# graph_spec.json·툴 계약 JSON 은 app/ 컨텍스트 밖(P3_설계)에 있으므로 서비스 안 사본(app/graph_spec.json,
# app/tools/contracts/*.json)을 넣고, 사본 = 정본인지는 tests/test_spec_sync.py 가 검사한다.

# ---- 1단계: 의존성·서비스 설치(uv.lock 기준, --frozen)
FROM python:3.12.16-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0
WORKDIR /srv
COPY services/agent-orchestrator/pyproject.toml services/agent-orchestrator/uv.lock services/agent-orchestrator/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY services/agent-orchestrator/app ./app
RUN uv sync --frozen --no-dev --no-editable

# ---- 2단계: 실행(빌드 도구 없음, 비루트)
FROM python:3.12.16-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PATH="/srv/.venv/bin:${PATH}"
WORKDIR /srv
COPY --from=build /srv/.venv /srv/.venv
RUN useradd --system --uid 10001 app
USER 10001
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8090/healthz',timeout=2).status==200 else 1)"
CMD ["uvicorn", "app.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8090", "--no-access-log"]
