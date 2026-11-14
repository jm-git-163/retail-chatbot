package com.moa.retail.gateway.requestid;

import java.util.UUID;
import java.util.regex.Pattern;

/**
 * X-Request-Id 규칙.
 * <ul>
 *   <li>들어온 값이 1~128자이고 문자 집합이 {@code [A-Za-z0-9._:-]} 이면 그대로 유지한다
 *       (UUID 36자, ULID, W3C traceparent 55자 등이 들어간다).</li>
 *   <li>없거나, 비었거나, 128자를 넘거나, 그 외 문자(공백·제어문자·따옴표·꺾쇠 등)가 있으면 버리고
 *       새 UUID(v4)를 만든다. 버린 원래 값은 로그에 남기지 않는다(로그 주입 방지).</li>
 * </ul>
 */
public final class RequestIds {

    public static final String HEADER = "X-Request-Id";
    public static final String MDC_KEY = "requestId";
    public static final int MAX_LENGTH = 128;

    private static final Pattern ALLOWED = Pattern.compile("^[A-Za-z0-9._:-]{1," + MAX_LENGTH + "}$");

    private RequestIds() {
    }

    public static boolean isValid(String value) {
        return value != null && ALLOWED.matcher(value).matches();
    }

    /** 유효하면 그대로, 아니면 새 UUID. */
    public static String resolve(String incoming) {
        return isValid(incoming) ? incoming : UUID.randomUUID().toString();
    }
}
