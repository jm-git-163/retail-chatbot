package com.moa.retail.chat.support;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.stream.Stream;

/**
 * 테스트용 SSE 클라이언트(JDK HttpClient). 줄이 도착하는 대로 읽고 프레임마다 수신 시각(nanoTime)을 기록한다.
 * 같은 JVM 의 FakeOrchestrator 송신 시각과 비교할 수 있다.
 */
public final class SseClient {

	private static final HttpClient HTTP = HttpClient.newBuilder()
		.version(HttpClient.Version.HTTP_1_1)
		.connectTimeout(Duration.ofSeconds(5))
		.build();

	public record Frame(String id, String event, String data, long receivedAt) {
	}

	public record Result(int status, String contentType, String requestIdHeader, List<Frame> frames,
			List<String> comments, String rawBody, long startedAt, long finishedAt) {

		public List<String> eventNames() {
			return this.frames.stream().map(Frame::event).toList();
		}

		public Frame last() {
			return this.frames.get(this.frames.size() - 1);
		}

	}

	private SseClient() {
	}

	public static HttpRequest.Builder post(int port, String path, String json, String requestId) {
		HttpRequest.Builder b = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
			.timeout(Duration.ofSeconds(30))
			.header("Content-Type", "application/json")
			.header("Accept", "text/event-stream")
			.POST(HttpRequest.BodyPublishers.ofString(json));
		if (requestId != null) {
			b.header("X-Request-Id", requestId);
		}
		return b;
	}

	/** 스트림을 끝까지 읽는다. maxFrames 에 도달하면 연결을 닫는다(클라이언트 중단 재현). */
	public static Result stream(HttpRequest request, int maxFrames) throws IOException, InterruptedException {
		long started = System.nanoTime();
		HttpResponse<Stream<String>> response = HTTP.send(request, HttpResponse.BodyHandlers.ofLines());
		List<Frame> frames = new ArrayList<>();
		List<String> comments = new ArrayList<>();
		StringBuilder raw = new StringBuilder();
		String id = null;
		String event = null;
		StringBuilder data = null;
		try (Stream<String> lines = response.body()) {
			Iterator<String> it = lines.iterator();
			while (it.hasNext()) {
				String line = it.next();
				raw.append(line).append('\n');
				if (line.isEmpty()) {
					if (data != null || event != null) {
						frames.add(new Frame(id, event, (data != null) ? data.toString() : null, System.nanoTime()));
						if (frames.size() >= maxFrames) {
							break;
						}
					}
					id = null;
					event = null;
					data = null;
				}
				else if (line.startsWith(":")) {
					comments.add(line.substring(1).strip());
				}
				else if (line.startsWith("id:")) {
					id = line.substring(3).strip();
				}
				else if (line.startsWith("event:")) {
					event = line.substring(6).strip();
				}
				else if (line.startsWith("data:")) {
					String d = line.substring(5);
					d = d.startsWith(" ") ? d.substring(1) : d;
					data = (data == null) ? new StringBuilder(d) : data.append('\n').append(d);
				}
			}
		}
		return new Result(response.statusCode(), response.headers().firstValue("Content-Type").orElse(""),
				response.headers().firstValue("X-Request-Id").orElse(null), frames, comments, raw.toString(), started,
				System.nanoTime());
	}

	public static HttpResponse<String> send(HttpRequest request) throws IOException, InterruptedException {
		return HTTP.send(request, HttpResponse.BodyHandlers.ofString());
	}

	public static HttpResponse<String> get(int port, String path) throws IOException, InterruptedException {
		return send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
			.timeout(Duration.ofSeconds(30))
			.GET()
			.build());
	}

	/**
	 * 순차 전달 판정: 첫 이벤트를 받은 시각이 orchestrator 가 마지막 이벤트를 보낸 시각보다 앞서야 한다.
	 * 중간 어디서든 모아서 보내면(버퍼링) false 가 된다.
	 */
	public static boolean deliveredIncrementally(Result result, List<Long> upstreamSendTimes) {
		if (result.frames().isEmpty() || upstreamSendTimes.isEmpty()) {
			return false;
		}
		long firstReceived = result.frames().get(0).receivedAt();
		long lastSent = upstreamSendTimes.get(upstreamSendTimes.size() - 1);
		return firstReceived < lastSent;
	}

}
