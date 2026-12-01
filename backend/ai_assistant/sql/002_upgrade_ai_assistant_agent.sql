-- AI BrandPlus Assistant V2: approval-gated application tools and audit trail.
-- Run against the existing ai_reviewer database AFTER 001_create_ai_assistant_tables.sql.
-- This migration does not modify users, auth_token, business_info, business_staff,
-- ai_brandplus_bulk, or existing campaign tables.
USE ai_reviewer;

CREATE TABLE IF NOT EXISTS ai_assistant_actions (
    action_id CHAR(36) NOT NULL,
    user_id BIGINT UNSIGNED NOT NULL,
    conversation_id CHAR(36) NOT NULL,
    action_type VARCHAR(80) NOT NULL,
    status ENUM('pending_approval','executing','completed','rejected','failed','expired') NOT NULL DEFAULT 'pending_approval',
    payload_json LONGTEXT NOT NULL,
    preview_json LONGTEXT NOT NULL,
    result_json LONGTEXT NULL,
    expires_at DATETIME(6) NOT NULL,
    approved_at DATETIME(6) NULL,
    completed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (action_id),
    KEY idx_ai_actions_user_status (user_id,status,created_at),
    KEY idx_ai_actions_conversation (conversation_id,status),
    KEY idx_ai_actions_expiry (status,expires_at),
    CONSTRAINT fk_ai_actions_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    CONSTRAINT fk_ai_actions_conversation FOREIGN KEY (conversation_id) REFERENCES ai_assistant_conversations(conversation_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ai_assistant_tool_audit (
    audit_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id BIGINT UNSIGNED NOT NULL,
    conversation_id CHAR(36) NOT NULL,
    tool_name VARCHAR(120) NOT NULL,
    status VARCHAR(40) NOT NULL,
    arguments_json LONGTEXT NULL,
    result_summary VARCHAR(1000) NOT NULL DEFAULT '',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (audit_id),
    KEY idx_ai_tool_audit_user_created (user_id,created_at),
    KEY idx_ai_tool_audit_conversation (conversation_id,created_at),
    CONSTRAINT fk_ai_tool_audit_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    CONSTRAINT fk_ai_tool_audit_conversation FOREIGN KEY (conversation_id) REFERENCES ai_assistant_conversations(conversation_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
