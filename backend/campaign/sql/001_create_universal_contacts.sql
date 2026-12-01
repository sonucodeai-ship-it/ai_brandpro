-- AI BrandPlus shared / universal contacts model (fresh installation).
-- Run this once before the Email channel schema. No user/auth table is created.
CREATE DATABASE IF NOT EXISTS ai_brandplus_bulk
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE ai_brandplus_bulk;

CREATE TABLE IF NOT EXISTS contact_groups (
  contact_group_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  group_name VARCHAR(120) NOT NULL,
  description VARCHAR(500) NOT NULL DEFAULT '',
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (contact_group_id),
  UNIQUE KEY uq_contact_groups_user_name (user_id, group_name),
  UNIQUE KEY uq_contact_groups_id_user (contact_group_id, user_id),
  KEY idx_contact_groups_user (user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contacts (
  contact_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  contact_group_id BIGINT UNSIGNED NOT NULL,
  email VARCHAR(254) NULL,
  phone_number VARCHAR(24) NULL,
  first_name VARCHAR(120) NOT NULL DEFAULT '',
  last_name VARCHAR(120) NOT NULL DEFAULT '',
  -- consent_status/source/at represent EMAIL marketing consent only.
  -- WhatsApp and SMS must implement their own channel-specific consent records.
  consent_status ENUM('subscribed','unsubscribed','suppressed') NOT NULL DEFAULT 'unsubscribed',
  consent_source VARCHAR(200) NOT NULL DEFAULT 'Not provided',
  consent_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (contact_id),
  UNIQUE KEY uq_contacts_id_user (contact_id, user_id),
  UNIQUE KEY uq_contacts_user_email (user_id, email),
  UNIQUE KEY uq_contacts_user_phone (user_id, phone_number),
  KEY idx_contacts_user_group (user_id, contact_group_id),
  KEY idx_contacts_group_owner (contact_group_id, user_id),
  KEY idx_contacts_email (email),
  KEY idx_contacts_phone (phone_number),
  CONSTRAINT chk_contacts_email_or_phone CHECK (email IS NOT NULL OR phone_number IS NOT NULL),
  CONSTRAINT fk_contacts_group_owner FOREIGN KEY (contact_group_id, user_id)
    REFERENCES contact_groups(contact_group_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;
