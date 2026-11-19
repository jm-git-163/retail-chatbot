# W1-P4-03 retrieval-service 이미지
# 빌드 컨텍스트 = 실습산출물/1주차/app (platform 정의 파일·시드를 이미지에 넣기 위해):
#   docker build -f services/retrieval-service/Dockerfile -t retrieval-service:0.1.0 .
# 제외 목록은 같은 폴더의 Dockerfile.dockerignore(BuildKit)가 맡는다.
FROM python:3.12.16-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# 1) 의존성만(uv.lock 그대로, --frozen) — 소스가 바뀌어도 이 층은 캐시
COPY services/retrieval-service/pyproject.toml services/retrieval-service/uv.lock services/retrieval-service/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# 2) 서비스 코드
COPY services/retrieval-service/src ./src
RUN uv sync --frozen --no-dev --no-editable

# 3) 런타임에 읽는 파일: 템플릿 Cypher·인덱스 정의(platform 원본 그대로), 시드
COPY platform/data /srv/platform-data
COPY data/seed /srv/seed

ENV PATH="/srv/.venv/bin:${PATH}" \
    PLATFORM_DATA_DIR=/srv/platform-data \
    SEED_DIR=/srv/seed

RUN useradd --system --uid 10001 app
USER 10001

EXPOSE 8091
# 헬스 체크(W1-P6-01): /healthz 200 = ok·degraded, 503 = 저장소 전부 다운. slim 이미지엔 curl 이 없어 python 으로 확인
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8091/healthz', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "retrieval_service.main:app", "--host", "0.0.0.0", "--port", "8091", "--no-access-log"]
