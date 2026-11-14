# syntax=docker/dockerfile:1
# web 이미지(W1-P4-05) — 다단계: node 로 정적 빌드 → nginx(비루트) 런타임.
# 빌드 컨텍스트 = 실습산출물/1주차/app (6개 서비스 공통 규칙). app/ 안에서:
#   docker build -f services/web/Dockerfile -t retail/web:0.1.0 .
# 제외 목록: services/web/Dockerfile.dockerignore (BuildKit 의 Dockerfile 별 dockerignore)

FROM node:22.12.0-alpine3.21 AS build
WORKDIR /src/services/web
COPY services/web/package.json services/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY services/web/ ./
# 실연동 빌드: 목업 모듈은 vite.config 가 자리표시자로 바꾸므로 app/data/seed 없이 빌드된다.
# vue-tsc 타입 검사는 목업·테스트가 시드 JSON 타입을 읽어 컨텍스트 밖 파일이 필요하므로 여기서는 생략하고,
# 저장소의 `npm run build`(vue-tsc --noEmit && vite build)로 검사한다.
ENV VITE_MOCK=false
RUN npx vite build

FROM nginxinc/nginx-unprivileged:1.27.3-alpine3.20 AS runtime
# 이미지 기본 사용자는 nginx(uid 101), 기본 포트 8080
COPY --chown=101:101 services/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chown=101:101 /src/services/web/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
