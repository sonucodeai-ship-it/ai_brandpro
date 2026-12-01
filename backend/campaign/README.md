# AI BrandPlus Campaign backend

The Campaign backend shares infrastructure and universal contact records across communication channels.

```text
backend/campaign/
├── config.py                 # Shared Campaign configuration
├── database.py               # Shared ai_brandplus_bulk MySQL pool
├── security.py               # Shared credential encryption
├── requirements.txt          # Shared dependencies (includes openpyxl for XLSX imports)
├── sql/
│   ├── 001_create_universal_contacts.sql
│   └── 002_migrate_email_contacts_to_universal_contacts.sql
├── email/                    # Email-specific implementation only
│   ├── email_config.py
│   ├── email_provider.py
│   ├── email_schemas.py
│   ├── email_security.py
│   ├── email_routes.py
│   ├── email_worker.py
│   └── sql/
├── whatsapp/                 # Future WhatsApp-only implementation
└── sms/                      # Future SMS-only implementation
```

## Universal contacts

- `contact_groups` belongs to a Campaign user (`user_id`) and stores named audiences.
- `contacts` stores one universal contact record with an email address, phone number, or both. At least one must be present.
- Every contact belongs to exactly one user-owned group. Composite database foreign keys prevent cross-tenant group and recipient assignment.
- Email consent fields (`consent_status`, `consent_source`, `consent_at`) apply only to email marketing. Future WhatsApp and SMS sending must maintain separate channel-specific consent evidence and suppression rules.
- Email campaigns can target a group or selected contacts. Only records with a non-null email address, subscribed email consent, and no suppression can be added to an email campaign.

## Existing installation migration

Back up `ai_brandplus_bulk`, then execute `sql/002_migrate_email_contacts_to_universal_contacts.sql` once. It creates a per-user `Imported Contacts` group, renames `email_contacts` to `contacts`, preserves existing contact rows, adds `phone_number`, and adds group foreign keys. It also adds nullable `contact_group_id` to existing campaign records. Do not drop or recreate the database.

For a fresh install, execute `sql/001_create_universal_contacts.sql` first, then `email/sql/001_create_gmail_campaign_schema.sql`.
