-- W1-P3-02 chat-service 초기 스키마 (Flyway V1)
-- 소유: chat-service. 계약: P3_설계/api/chat.yaml (Conversation·Message·Feedback)
-- 개인정보: message.content 에는 chat-service가 마스킹한 값만 저장한다(AC-FR17-2, NFR-04).

CREATE SCHEMA IF NOT EXISTS chat;

CREATE TABLE chat.conversation (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    title       VARCHAR(100),                                   -- Spring AI(chat-small) 요약 제목, 생성 전에는 NULL
    user_type   VARCHAR(10)  NOT NULL CHECK (user_type IN ('customer', 'marketer')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX ix_conversation_updated ON chat.conversation (updated_at DESC);    -- GET /api/chat/conversations 최근순

CREATE TABLE chat.message (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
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
    CHECK (role = 'assistant' OR (intent IS NULL AND variants IS NULL AND usage IS NULL)),
    CHECK (jsonb_typeof(citations) = 'array')
);
CREATE INDEX ix_message_conversation_created ON chat.message (conversation_id, created_at);  -- 시간순 재조회(AC-FR15-2)
CREATE INDEX ix_message_intent ON chat.message (intent) WHERE role = 'assistant';
CREATE INDEX ix_message_request ON chat.message (request_id);

CREATE TABLE chat.feedback (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id  UUID         NOT NULL UNIQUE REFERENCES chat.message (id) ON DELETE CASCADE,  -- 응답당 1건(다시 누르면 갱신)
    rating      VARCHAR(4)   NOT NULL CHECK (rating IN ('up', 'down')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX ix_feedback_created ON chat.feedback (created_at DESC);
CREATE INDEX ix_feedback_rating  ON chat.feedback (rating);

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

-- 시나리오별 👍 비율(GET /api/chat/feedback/stats, AC-FR16-2)
CREATE VIEW chat.feedback_stats AS
SELECT m.intent,
       COUNT(*) FILTER (WHERE f.rating = 'up')   AS up,
       COUNT(*) FILTER (WHERE f.rating = 'down') AS down,
       ROUND(COUNT(*) FILTER (WHERE f.rating = 'up')::numeric / NULLIF(COUNT(*), 0), 4) AS up_ratio
FROM chat.feedback f
JOIN chat.message m ON m.id = f.message_id
GROUP BY m.intent;
