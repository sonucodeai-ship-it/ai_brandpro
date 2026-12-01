-- AI BrandPlus Gmail SMTP Campaign tables (fresh installation).
-- Run campaign/sql/001_create_universal_contacts.sql first. This database contains no users/auth table.
CREATE DATABASE IF NOT EXISTS ai_brandplus_bulk
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE ai_brandplus_bulk;

CREATE TABLE IF NOT EXISTS email_smtp_accounts (
  account_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  smtp_email VARCHAR(254) NOT NULL,
  smtp_host VARCHAR(100) NOT NULL DEFAULT 'smtp.gmail.com',
  smtp_port SMALLINT UNSIGNED NOT NULL DEFAULT 587,
  app_password_encrypted BLOB NOT NULL,
  from_name VARCHAR(120) NOT NULL DEFAULT '',
  account_status ENUM('connected','error','disabled') NOT NULL DEFAULT 'connected',
  last_tested_at DATETIME(6) NULL,
  next_send_at DATETIME(6) NULL,
  last_error_code VARCHAR(60) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (account_id),
  UNIQUE KEY uq_email_smtp_user_email (user_id, smtp_email),
  KEY idx_email_smtp_ready (account_status, next_send_at),
  KEY idx_email_smtp_user (user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS email_suppressions (
  suppression_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  email VARCHAR(254) NOT NULL,
  reason ENUM('unsubscribe','manual','complaint','hard_bounce') NOT NULL DEFAULT 'unsubscribe',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (suppression_id),
  UNIQUE KEY uq_email_suppression_user_email (user_id, email),
  KEY idx_email_suppression_email (user_id, email)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS email_campaigns (
  campaign_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  smtp_account_id BIGINT UNSIGNED NOT NULL,
  contact_group_id BIGINT UNSIGNED NULL,
  idempotency_key CHAR(36) NOT NULL,
  name VARCHAR(160) NOT NULL,
  subject VARCHAR(200) NOT NULL,
  content_text MEDIUMTEXT NOT NULL,
  content_html MEDIUMTEXT NULL,
  postal_address VARCHAR(500) NOT NULL,
  status ENUM('scheduled','sending','paused','completed','cancelled','failed') NOT NULL DEFAULT 'sending',
  pause_reason VARCHAR(60) NULL,
  scheduled_at DATETIME(6) NULL,
  resume_at DATETIME(6) NULL,
  total_recipients INT UNSIGNED NOT NULL DEFAULT 0,
  sent_count INT UNSIGNED NOT NULL DEFAULT 0,
  failed_count INT UNSIGNED NOT NULL DEFAULT 0,
  skipped_count INT UNSIGNED NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  completed_at DATETIME(6) NULL,
  PRIMARY KEY (campaign_id),
  UNIQUE KEY uq_email_campaign_idempotency (user_id, idempotency_key),
  KEY idx_email_campaign_worker (status, scheduled_at, resume_at),
  KEY idx_email_campaign_user_created (user_id, created_at),
  KEY idx_email_campaign_smtp (smtp_account_id, status),
  KEY idx_email_campaign_group_owner (contact_group_id, user_id),
  CONSTRAINT fk_email_campaign_group_owner FOREIGN KEY (contact_group_id, user_id)
    REFERENCES contact_groups(contact_group_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_email_campaign_smtp FOREIGN KEY (smtp_account_id)
    REFERENCES email_smtp_accounts(account_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS email_campaign_recipients (
  recipient_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  campaign_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NOT NULL,
  contact_id BIGINT UNSIGNED NOT NULL,
  email VARCHAR(254) NOT NULL,
  first_name VARCHAR(120) NOT NULL DEFAULT '',
  last_name VARCHAR(120) NOT NULL DEFAULT '',
  status ENUM('queued','sending','sent','failed','skipped') NOT NULL DEFAULT 'queued',
  attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
  next_attempt_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  lease_until DATETIME(6) NULL,
  last_error_code VARCHAR(60) NULL,
  last_error_message VARCHAR(500) NULL,
  sent_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (recipient_id),
  UNIQUE KEY uq_campaign_recipient (campaign_id, contact_id),
  KEY idx_recipient_worker (status, next_attempt_at, lease_until, recipient_id),
  KEY idx_recipient_campaign_status (campaign_id, status),
  KEY idx_recipient_user_sent (user_id, sent_at),
  KEY idx_email_recipient_contact_owner (contact_id, user_id),
  CONSTRAINT fk_email_recipient_campaign FOREIGN KEY (campaign_id)
    REFERENCES email_campaigns(campaign_id) ON DELETE CASCADE,
  CONSTRAINT fk_email_recipient_contact_owner FOREIGN KEY (contact_id, user_id)
    REFERENCES contacts(contact_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS email_campaign_events (
  event_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  recipient_id BIGINT UNSIGNED NULL,
  event_type VARCHAR(40) NOT NULL,
  event_message VARCHAR(500) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (event_id),
  KEY idx_email_event_campaign (campaign_id, created_at),
  CONSTRAINT fk_email_event_campaign FOREIGN KEY (campaign_id)
    REFERENCES email_campaigns(campaign_id) ON DELETE CASCADE
) ENGINE=InnoDB;
