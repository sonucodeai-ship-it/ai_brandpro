-- AI BrandPlus platform-level assistant foundation
-- Run against ai_reviewer (the existing master application database).
-- Does not create users, does not change existing campaign tables.

USE ai_reviewer;

CREATE TABLE IF NOT EXISTS ai_assistant_conversations (
    conversation_id CHAR(36) NOT NULL,
    user_id BIGINT UNSIGNED NOT NULL,
    title VARCHAR(160) NOT NULL DEFAULT 'New conversation',
    status ENUM('active','archived') NOT NULL DEFAULT 'active',
    provider VARCHAR(40) NOT NULL DEFAULT 'gemini',
    model VARCHAR(120) NOT NULL,
    provider_interaction_id VARCHAR(255) NULL,
    provider_key_name VARCHAR(80) NULL,
    processing_until DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    last_message_at DATETIME(6) NULL,
    PRIMARY KEY (conversation_id),
    KEY idx_ai_assistant_user_activity (user_id, status, last_message_at),
    KEY idx_ai_assistant_processing (processing_until),
    CONSTRAINT fk_ai_assistant_conversation_user
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ai_assistant_messages (
    message_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    conversation_id CHAR(36) NOT NULL,
    role ENUM('user','assistant') NOT NULL,
    content LONGTEXT NOT NULL,
    status ENUM('pending','completed','failed') NOT NULL DEFAULT 'completed',
    provider_interaction_id VARCHAR(255) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (message_id),
    KEY idx_ai_assistant_message_history (conversation_id, message_id),
    KEY idx_ai_assistant_message_status (conversation_id, status, message_id),
    CONSTRAINT fk_ai_assistant_message_conversation
        FOREIGN KEY (conversation_id)
        REFERENCES ai_assistant_conversations(conversation_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
