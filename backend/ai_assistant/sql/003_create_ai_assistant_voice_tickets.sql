-- One-use, short-lived tickets for authenticated Gemini Live WebSocket sessions.
-- The browser receives the raw random ticket once; only its SHA-256 digest is stored.
USE ai_reviewer;

CREATE TABLE IF NOT EXISTS ai_assistant_voice_tickets (
    ticket_hash CHAR(64) NOT NULL,
    user_id BIGINT UNSIGNED NOT NULL,
    conversation_id CHAR(36) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    consumed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (ticket_hash),
    KEY idx_ai_voice_ticket_expiry (expires_at),
    KEY idx_ai_voice_ticket_user (user_id, created_at),
    KEY idx_ai_voice_ticket_conversation (conversation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
