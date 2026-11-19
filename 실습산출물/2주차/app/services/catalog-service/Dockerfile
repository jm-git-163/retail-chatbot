# W1-P6-01 catalog-service 이미지 — 다단계: JDK 로 bootJar 빌드 → JRE(alpine)로 실행, 비루트(uid 10001)
# 빌드 컨텍스트 = 실습산출물/1주차/app (다른 서비스와 같은 규칙):
#   docker build -f services/catalog-service/Dockerfile -t retail/catalog-service:0.1.0 .
# 제외 목록은 같은 폴더의 Dockerfile.dockerignore(BuildKit 의 Dockerfile 별 .dockerignore)가 맡는다.
FROM eclipse-temurin:21.0.13_9-jdk-noble AS build
WORKDIR /workspace/app
COPY services/catalog-service services/catalog-service
# build.gradle 이 ../../data/seed(시드 정본)를 jar 안 classpath:seed/ 로 넣는다
COPY data/seed data/seed
WORKDIR /workspace/app/services/catalog-service
# 테스트는 W1-P5-02 test-all.ps1 에서 돌리므로 이미지 빌드에서는 건너뛴다. Gradle 캐시는 BuildKit 캐시 마운트로 재사용.
RUN --mount=type=cache,target=/root/.gradle sh ./gradlew --no-daemon -q bootJar -x test \
 && cp build/libs/catalog-service-0.0.1-SNAPSHOT.jar /workspace/app.jar

FROM eclipse-temurin:21.0.13_9-jre-alpine-3.24
RUN addgroup -S -g 10001 app && adduser -S -u 10001 -G app app
WORKDIR /app
COPY --from=build --chown=10001:10001 /workspace/app.jar /app/app.jar
USER 10001
ENV SERVER_PORT=8082
EXPOSE 8082
# 헬스 체크: readiness(K8s 프로브와 같은 경로). alpine 의 busybox wget 사용
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --retries=3 \
  CMD wget -qO- "http://127.0.0.1:${SERVER_PORT}/actuator/health/readiness" | grep -q '"UP"' || exit 1
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75", "-jar", "/app/app.jar"]
