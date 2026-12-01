-- ONE-TIME migration for an existing Gmail SMTP V2 installation.
-- BACK UP ai_brandplus_bulk before running. Do not run twice.
-- This preserves all existing contacts and assigns them to a per-user
-- "Imported Contacts" group. It does not change campaign or recipient IDs.
USE ai_brandplus_bulk;

CREATE TABLE contact_groups (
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

INSERT INTO contact_groups (user_id, group_name, description)
SELECT DISTINCT user_id, 'Imported Contacts', 'Automatically created during universal contacts migration.'
FROM email_contacts;

RENAME TABLE email_contacts TO contacts;

ALTER TABLE contacts
  MODIFY COLUMN email VARCHAR(254) NULL,
  MODIFY COLUMN consent_status ENUM('subscribed','unsubscribed','suppressed') NOT NULL DEFAULT 'unsubscribed',
  MODIFY COLUMN consent_source VARCHAR(200) NOT NULL DEFAULT 'Not provided',
  ADD COLUMN phone_number VARCHAR(24) NULL AFTER email,
  ADD COLUMN contact_group_id BIGINT UNSIGNED NULL AFTER user_id;

UPDATE contacts c
INNER JOIN contact_groups g
  ON g.user_id=c.user_id AND g.group_name='Imported Contacts'
SET c.contact_group_id=g.contact_group_id;

ALTER TABLE contacts
  MODIFY COLUMN contact_group_id BIGINT UNSIGNED NOT NULL,
  DROP INDEX uq_email_contact_user_email,
  DROP INDEX idx_email_contact_user_consent,
  DROP INDEX idx_email_contact_email,
  ADD UNIQUE KEY uq_contacts_id_user (contact_id, user_id),
  ADD UNIQUE KEY uq_contacts_user_email (user_id, email),
  ADD UNIQUE KEY uq_contacts_user_phone (user_id, phone_number),
  ADD KEY idx_contacts_user_consent (user_id, consent_status),
  ADD KEY idx_contacts_user_group (user_id, contact_group_id),
  ADD KEY idx_contacts_group_owner (contact_group_id, user_id),
  ADD KEY idx_contacts_email (email),
  ADD KEY idx_contacts_phone (phone_number),
  ADD CONSTRAINT chk_contacts_email_or_phone CHECK (email IS NOT NULL OR phone_number IS NOT NULL),
  ADD CONSTRAINT fk_contacts_group_owner FOREIGN KEY (contact_group_id, user_id)
    REFERENCES contact_groups(contact_group_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE;

ALTER TABLE email_campaign_recipients
  DROP FOREIGN KEY fk_email_recipient_contact,
  ADD KEY idx_email_recipient_contact_owner (contact_id, user_id),
  ADD CONSTRAINT fk_email_recipient_contact_owner FOREIGN KEY (contact_id, user_id)
    REFERENCES contacts(contact_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE;

ALTER TABLE email_campaigns
  ADD COLUMN contact_group_id BIGINT UNSIGNED NULL AFTER smtp_account_id,
  ADD KEY idx_email_campaign_group_owner (contact_group_id, user_id),
  ADD CONSTRAINT fk_email_campaign_group_owner FOREIGN KEY (contact_group_id, user_id)
    REFERENCES contact_groups(contact_group_id, user_id) ON DELETE RESTRICT ON UPDATE CASCADE;

-- The recipient FK is explicitly rebuilt as a composite (contact_id,user_id)
-- reference so a recipient cannot reference another tenant's contact.
-- Verify after migration using SHOW CREATE TABLE for both tables.
