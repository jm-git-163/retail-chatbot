-- W1-P3-02 chat-service 초기 스키마 (Flyway V1)
-- 소유: chat-service. 계약: P3_설계/api/chat.yaml (Conversation·Message·Feedback)
-- 개인정보: message.content 에는 chat-service가 마스킹한 값만 저장한다(AC-FR17-2, NFR-04).
--           conversation.title 도 마스킹된 content 로만 만든다(원문 입력을 요약 모델에 넘기지 않는다).

CREATE SCHEMA IF NOT EXISTS chat;

CREATE TABLE chat.conversation (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    title       VARCHAR(100),                                   -- Spring AI(chat-small) 요약 제목, 생성 전에는 NULL
    user_type   VARCHAR(10)  NOT NULL CHECK (user_type IN ('customer', 'marketer')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
COMMENT ON COLUMN chat.conversation.title IS
    '요약 제목. 마스킹된 message.content 로만 생성한다(원문 금지, AC-FR17-2·NFR-04, 설계서 D-6)';
CREATE INDEX ix_conversation_updated ON chat.conversation (updated_at DESC);    -- GET /api/chat/conversations 최근순

CREATE TABLE chat.message (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    seq             BIGINT       GENERATED ALWAYS AS IDENTITY UNIQUE,  -- 저장 순서(정렬 키). created_at 은 같은 값이 나올 수 있다
    conversation_id UUID         NOT NULL REFERENCES chat.conversation (id) ON DELETE CASCADE,
    role            VARCHAR(10)  NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT         NOT NULL,                      -- 마스킹된 값
    intent          VARCHAR(20)  CHECK (intent IN ('S1', 'S2', 'S3', 'S4', 'out_of_scope')),
    citations       JSONB        NOT NULL DEFAULT '[]'::jsonb,  -- Citation 배열(chat.yaml)
    variants        JSONB,                                      -- S4 안별 결과(Variant 배열)
    needs_check     BOOLEAN      NOT NULL DEFAULT FALSE,
    pii_masked      BOOLEAN      NOT NULL DEFAULT FALSE,
    usage           JSONB,                                      -- model·prompt_tokens·completion_tokens
    request_id      VARCHAR(64),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT message_user_fields_null CHECK (role = 'assistant' OR (intent IS NULL AND variants IS NULL AND usage IS NULL)),
    CONSTRAINT message_assistant_intent CHECK (role = 'user' OR intent IS NOT NULL),  -- assistant 는 intent 필수 → feedback_stats 에 intent NULL 행 없음
    CONSTRAINT message_citations_array CHECK (jsonb_typeof(citations) = 'array')
);
CREATE INDEX ix_message_conversation_seq ON chat.message (conversation_id, seq);  -- 대화별 저장 순 재조회(AC-FR15-2)
CREATE INDEX ix_message_request ON chat.message (request_id);                    -- X-Request-Id 추적(NFR-05)

-- 피드백: 응답당 1건. 다시 누르면 덮어쓴다(마지막 평가만 남김).
-- 앱 규칙: INSERT … ON CONFLICT (message_id) DO UPDATE SET rating = EXCLUDED.rating
--          created_at = 첫 평가 시각(유지), updated_at = 마지막 평가 시각(트리거가 갱신). 통계는 현재 rating 기준.
CREATE TABLE chat.feedback (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id  UUID         NOT NULL UNIQUE REFERENCES chat.message (id) ON DELETE CASCADE,
    rating      VARCHAR(4)   NOT NULL CHECK (rating IN ('up', 'down')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
-- 피드백 목록(SCR-04)은 마지막 평가 순. rating(값 2종)은 인덱스를 두지 않는다(목록 필터는 이 인덱스 순서로 읽으며 거른다).
CREATE INDEX ix_feedback_updated ON chat.feedback (updated_at DESC);

-- 피드백은 assistant 메시지에만 남길 수 있다
CREATE FUNCTION chat.feedback_assistant_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT role FROM chat.message WHERE id = NEW.message_id) <> 'assistant' THEN
        RAISE EXCEPTION 'feedback is allowed only on assistant messages';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_feedback_assistant_only
    BEFORE INSERT OR UPDATE ON chat.feedback
    FOR EACH ROW EXECUTE FUNCTION chat.feedback_assistant_only();

-- 재평가 시 updated_at 갱신(앱이 빠뜨려도 DB가 보장)
CREATE FUNCTION chat.feedback_touch() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    NEW.created_at := OLD.created_at;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_feedback_touch
    BEFORE UPDATE ON chat.feedback
    FOR EACH ROW EXECUTE FUNCTION chat.feedback_touch();

-- 시나리오별 👍 비율(GET /api/chat/feedback/stats, AC-FR16-2). 피드백은 assistant 에만, assistant 는 intent 필수 → intent NULL 행 없음
CREATE VIEW chat.feedback_stats AS
SELECT m.intent,
       COUNT(*) FILTER (WHERE f.rating = 'up')   AS up,
       COUNT(*) FILTER (WHERE f.rating = 'down') AS down,
       ROUND(COUNT(*) FILTER (WHERE f.rating = 'up')::numeric / NULLIF(COUNT(*), 0), 4) AS up_ratio
FROM chat.feedback f
JOIN chat.message m ON m.id = f.message_id
GROUP BY m.intent;
