package com.moa.retail.gateway.support;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 하위 서비스 대역(JDK 내장 HttpServer). 추가 의존성 없이 실제 TCP 로 뜬다.
 * <ul>
 *   <li>모든 요청을 기록한다(서비스 이름, 메서드, 경로, X-Request-Id).</li>
 *   <li>일반 경로: {@code ?delayMs=N} 만큼 기다린 뒤 {@code {"service":"<name>","path":"..."}} JSON 200.
 *       응답에 일부러 {@code X-Request-Id: upstream-overwrite} 를 넣는다(게이트웨이가 덮어쓰는지 확인용).</li>
 *   <li>{@code POST /api/chat/stream}: text/event-stream 으로 이벤트를 시간차로 보낸다.
 *       {@code ?headerDelayMs=&gapMs=&count=} 로 조절. 각 이벤트를 쓰기 직전의 System.nanoTime() 을 기록한다.</li>
 * </ul>
 */
public final class StubUpstream implements AutoCloseable {

    public record Recorded(String service, String method, String path, List<String> requestIds) {
    }

    private final String name;
    private final HttpServer server;
    private final ExecutorService executor = Executors.newCachedThreadPool();
    private final List<Recorded> requests = new CopyOnWriteArrayList<>();
    /** 스트림 키(쿼리 key=) → 이벤트별 송신 시각(nanoTime). */
    private final Map<String, List<Long>> sseSendTimes = new ConcurrentHashMap<>();

    public StubUpstream(String name) {
        this.name = name;
        try {
            this.server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        server.createContext("/", this::handle);
        server.setExecutor(executor);
        server.start();
    }

    public String baseUrl() {
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    public List<Recorded> requests() {
        return requests;
    }

    public List<Recorded> requestsWithPath(String path) {
        return requests.stream().filter(r -> r.path().equals(path)).toList();
    }

    public List<Long> sseSendTimes(String key) {
        return sseSendTimes.getOrDefault(key, List.of());
    }

    public void reset() {
        requests.clear();
        sseSendTimes.clear();
    }

    private void handle(HttpExchange ex) throws IOException {
        String path = ex.getRequestURI().getPath();
        Map<String, String> query = parseQuery(ex.getRequestURI().getRawQuery());
        List<String> ids = ex.getRequestHeaders().getOrDefault("X-Request-Id", List.of());
        requests.add(new Recorded(name, ex.getRequestMethod(), path, List.copyOf(ids)));
        ex.getRequestBody().readAllBytes();
        try {
            if ("/api/chat/stream".equals(path) && "POST".equals(ex.getRequestMethod())) {
                stream(ex, query);
            } else {
                sleep(longParam(query, "delayMs", 0));
                byte[] body = ("{\"service\":\"" + name + "\",\"path\":\"" + path + "\"}")
                        .getBytes(StandardCharsets.UTF_8);
                ex.getResponseHeaders().set("Content-Type", "application/json");
                ex.getResponseHeaders().set("X-Request-Id", "upstream-overwrite");
                ex.sendResponseHeaders(200, body.length);
                try (OutputStream os = ex.getResponseBody()) {
                    os.write(body);
                }
            }
        } catch (IOException ignored) {
            // 게이트웨이가 타임아웃으로 연결을 끊은 경우 — 정상 시나리오
        } finally {
            ex.close();
        }
    }

    private void stream(HttpExchange ex, Map<String, String> query) throws IOException {
        long headerDelay = longParam(query, "headerDelayMs", 0);
        long gap = longParam(query, "gapMs", 300);
        int count = (int) longParam(query, "count", 3);
        String key = query.getOrDefault("key", "default");
        List<Long> times = new CopyOnWriteArrayList<>();
        sseSendTimes.put(key, times);

        sleep(headerDelay);
        ex.getResponseHeaders().set("Content-Type", "text/event-stream");
        ex.getResponseHeaders().set("Cache-Control", "no-cache");
        ex.getResponseHeaders().set("X-Accel-Buffering", "no");
        ex.sendResponseHeaders(200, 0); // 0 = chunked
        try (OutputStream os = ex.getResponseBody()) {
            for (int i = 0; i < count; i++) {
                if (i > 0) {
                    sleep(gap);
                }
                String frame = "id: " + i + "\nevent: token\ndata: {\"seq\":" + i + ",\"text\":\"t" + i + "\"}\n\n";
                times.add(System.nanoTime());
                os.write(frame.getBytes(StandardCharsets.UTF_8));
                os.flush();
            }
        }
    }

    private static Map<String, String> parseQuery(String raw) {
        Map<String, String> m = new ConcurrentHashMap<>();
        if (raw == null || raw.isEmpty()) {
            return m;
        }
        for (String pair : raw.split("&")) {
            int i = pair.indexOf('=');
            if (i > 0) {
                m.put(pair.substring(0, i), pair.substring(i + 1));
            }
        }
        return m;
    }

    private static long longParam(Map<String, String> q, String k, long def) {
        String v = q.get(k);
        return v == null ? def : Long.parseLong(v);
    }

    private static void sleep(long ms) {
        if (ms <= 0) {
            return;
        }
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    public void close() {
        server.stop(0);
        executor.shutdownNow();
    }
}
