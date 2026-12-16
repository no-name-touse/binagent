-- Core schema aligned 1:1 with BinAgent Python Alembic migrations (0001..0012) + Outbox table

CREATE TABLE users (
    id              VARCHAR(36) PRIMARY KEY,
    email           VARCHAR(254) NOT NULL UNIQUE,
    nickname        VARCHAR(40)  NOT NULL,
    password_hash   VARCHAR(255),
    created_at      BIGINT       NOT NULL,
    updated_at      BIGINT       NOT NULL,
    last_login_at   BIGINT       NOT NULL
);

CREATE TABLE email_login_codes (
    email           VARCHAR(254) PRIMARY KEY,
    digest          VARCHAR(64)  NOT NULL DEFAULT '',
    expires_at      BIGINT       NOT NULL DEFAULT 0,
    attempts        INTEGER      NOT NULL DEFAULT 0,
    consumed        BOOLEAN      NOT NULL DEFAULT TRUE,
    last_sent_at    BIGINT       NOT NULL DEFAULT 0
);
CREATE INDEX ix_email_login_codes_expires_at ON email_login_codes (expires_at);
CREATE INDEX ix_email_login_codes_last_sent_at ON email_login_codes (last_sent_at);

CREATE TABLE password_reset_codes (
    email                VARCHAR(254) PRIMARY KEY,
    digest               VARCHAR(64)  NOT NULL DEFAULT '',
    password_fingerprint VARCHAR(64)  NOT NULL DEFAULT '',
    expires_at           BIGINT       NOT NULL DEFAULT 0,
    attempts             INTEGER      NOT NULL DEFAULT 0,
    consumed             BOOLEAN      NOT NULL DEFAULT TRUE,
    last_sent_at         BIGINT       NOT NULL DEFAULT 0
);
CREATE INDEX ix_password_reset_codes_expires_at ON password_reset_codes (expires_at);
CREATE INDEX ix_password_reset_codes_last_sent_at ON password_reset_codes (last_sent_at);

CREATE TABLE auth_sessions (
    digest          VARCHAR(64) PRIMARY KEY,
    user_id         VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at      BIGINT      NOT NULL,
    expires_at      BIGINT      NOT NULL
);
CREATE INDEX ix_auth_sessions_user_id ON auth_sessions (user_id);
CREATE INDEX ix_auth_sessions_expires_at ON auth_sessions (expires_at);

CREATE TABLE auth_rate_limits (
    key             VARCHAR(64) PRIMARY KEY,
    count           INTEGER     NOT NULL,
    expires_at      BIGINT      NOT NULL
);
CREATE INDEX ix_auth_rate_limits_expires_at ON auth_rate_limits (expires_at);

CREATE TABLE conversations (
    id               VARCHAR(36) PRIMARY KEY,
    user_id          VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title            VARCHAR(80) NOT NULL DEFAULT '新对话',
    pinned           BOOLEAN     NOT NULL DEFAULT FALSE,
    title_customized BOOLEAN     NOT NULL DEFAULT FALSE,
    next_sequence    INTEGER     NOT NULL DEFAULT 1,
    created_at       BIGINT      NOT NULL,
    updated_at       BIGINT      NOT NULL
);
CREATE INDEX ix_conversations_user_id ON conversations (user_id);
CREATE INDEX ix_conversations_updated_at ON conversations (updated_at);

CREATE TABLE chat_messages (
    id                VARCHAR(36) PRIMARY KEY,
    conversation_id   VARCHAR(36) NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sequence          INTEGER     NOT NULL,
    role              VARCHAR(16) NOT NULL,
    text              TEXT        NOT NULL,
    client_message_id VARCHAR(36),
    analysis          JSONB,
    created_at        BIGINT      NOT NULL,
    CONSTRAINT uq_message_sequence UNIQUE (conversation_id, sequence),
    CONSTRAINT uq_message_client_id UNIQUE (conversation_id, client_message_id)
);
CREATE INDEX ix_chat_messages_conversation_id ON chat_messages (conversation_id);

CREATE TABLE chat_attachments (
    id                 VARCHAR(36) PRIMARY KEY,
    message_id         VARCHAR(36) NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
    kind               VARCHAR(16) NOT NULL,
    position           INTEGER     NOT NULL DEFAULT 0,
    mime_type          VARCHAR(32) NOT NULL,
    width              INTEGER     NOT NULL,
    height             INTEGER     NOT NULL,
    size_bytes         INTEGER     NOT NULL,
    data               BYTEA,
    preview_data       BYTEA,
    object_key         VARCHAR(255),
    preview_object_key VARCHAR(255),
    watermark_id       VARCHAR(20),
    watermark_verified BOOLEAN     NOT NULL DEFAULT FALSE,
    output_sha256      VARCHAR(64)
);
CREATE INDEX ix_chat_attachments_message_id ON chat_attachments (message_id);
CREATE UNIQUE INDEX uq_attachment_watermark_id ON chat_attachments (watermark_id);

CREATE TABLE generation_jobs (
    id                VARCHAR(36)  PRIMARY KEY,
    conversation_id   VARCHAR(36)  NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_message_id   VARCHAR(36)  NOT NULL UNIQUE REFERENCES chat_messages(id) ON DELETE CASCADE,
    status_message_id VARCHAR(36)  NOT NULL UNIQUE REFERENCES chat_messages(id) ON DELETE CASCADE,
    output_message_id VARCHAR(36)  REFERENCES chat_messages(id) ON DELETE SET NULL,
    status            VARCHAR(24)  NOT NULL DEFAULT 'awaiting_service',
    original_prompt   TEXT         NOT NULL,
    aspect_ratio      VARCHAR(8)   NOT NULL DEFAULT '1:1',
    resolution        VARCHAR(2)   NOT NULL DEFAULT '4K',
    generation_mode   VARCHAR(6)   NOT NULL DEFAULT 'normal',
    enhanced_prompt   TEXT,
    requirements      JSONB,
    error_message     VARCHAR(500),
    created_at        BIGINT       NOT NULL,
    updated_at        BIGINT       NOT NULL,
    watermark_id      VARCHAR(20)
);
CREATE INDEX ix_generation_jobs_conversation_id ON generation_jobs (conversation_id);
CREATE INDEX ix_generation_jobs_output_message ON generation_jobs (output_message_id);
CREATE UNIQUE INDEX uq_generation_watermark_id ON generation_jobs (watermark_id);

CREATE TABLE generation_job_inputs (
    job_id        VARCHAR(36) NOT NULL REFERENCES generation_jobs(id) ON DELETE CASCADE,
    position      INTEGER     NOT NULL,
    attachment_id VARCHAR(36) NOT NULL REFERENCES chat_attachments(id) DEFERRABLE INITIALLY DEFERRED,
    role          VARCHAR(16) NOT NULL,
    PRIMARY KEY (job_id, position),
    CONSTRAINT ck_job_inputs_position CHECK (position >= 0 AND position < 4),
    CONSTRAINT ck_job_inputs_role CHECK (role IN ('base', 'reference') AND (role <> 'base' OR position = 0)),
    CONSTRAINT uq_job_inputs_attachment UNIQUE (job_id, attachment_id)
);
CREATE INDEX ix_generation_job_inputs_attachment_id ON generation_job_inputs (attachment_id);

-- Transactional Outbox table for reliable DB -> RabbitMQ event delivery
CREATE TABLE outbox_events (
    id          VARCHAR(36) PRIMARY KEY,
    event_type  VARCHAR(64) NOT NULL,
    payload     JSONB       NOT NULL,
    status      VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    attempts    INTEGER     NOT NULL DEFAULT 0,
    created_at  BIGINT      NOT NULL,
    sent_at     BIGINT
);
