package com.moa.retail.gateway.support;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

/** 게이트웨이에 실제 HTTP 로 요청하는 JDK HttpClient 래퍼(HTTP/1.1 고정). */
public final class TestHttp {

    /** SSE 읽기 결과: 상태, 헤더 Content-Type, data 줄 내용과 각 줄 도착 시각(nanoTime). */
    public record SseResult(int status, String contentType, String requestId, List<String> data, List<Long> arrivals) {
    }

    private final HttpClient client = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(5))
            .build();
    private final String base;

    public TestHttp(int port) {
        this.base = "http://127.0.0.1:" + port;
    }

    public HttpRequest.Builder request(String pathAndQuery) {
        return HttpRequest.newBuilder(URI.create(base + pathAndQuery)).timeout(Duration.ofSeconds(20));
    }

    public HttpResponse<String> send(HttpRequest request) {
        try {
            return client.send(request, HttpResponse.BodyHandlers.ofString());
        } catch (IOException e) {
            throw new IllegalStateException(e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(e);
        }
    }

    public HttpResponse<String> get(String pathAndQuery) {
        return send(request(pathAndQuery).GET().build());
    }

    /** POST 후 응답 본문을 줄 단위로 읽으면서 data: 줄의 도착 시각을 잰다. */
    public SseResult postSse(String pathAndQuery, String jsonBody) {
        HttpRequest req = request(pathAndQuery)
                .header("Content-Type", "application/json")
                .header("Accept", "text/event-stream")
                .POST(HttpRequest.BodyPublishers.ofString(jsonBody))
                .build();
        try {
            HttpResponse<InputStream> resp = client.send(req, HttpResponse.BodyHandlers.ofInputStream());
            List<String> data = new ArrayList<>();
            List<Long> arrivals = new ArrayList<>();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(resp.body(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (line.startsWith("data:")) {
                        arrivals.add(System.nanoTime());
                        data.add(line.substring(5).trim());
                    }
                }
            }
            return new SseResult(resp.statusCode(),
                    resp.headers().firstValue("Content-Type").orElse(null),
                    resp.headers().firstValue("X-Request-Id").orElse(null),
                    data, arrivals);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(e);
        }
    }
}
