# Email channel

Email-specific modules use the `email_` filename prefix. Universal contacts and database infrastructure are shared at `backend/campaign/`.

## Contact workflow

- Manage groups through `/api/campaign/email/contact-groups`.
- Create contacts through `/api/campaign/email/contacts`, assigning a required `contact_group_id`.
- Import `.csv` and `.xlsx` files through `/api/campaign/email/contacts/import`, selecting one group for the imported rows.
- Supported columns: `email`, `phone_number` (aliases: `phone`, `mobile`, `mobile_number`), `first_name`, `last_name`. At least email or phone must be present for each row.
- If a row contains an email address, the importer requires explicit confirmation of marketing consent and a consent source. Phone-only rows do not become email subscribers.
- Email campaign audience selection supports all eligible contacts in a selected group or selected records within that group.

The MySQL schema names and channel-specific campaign table names are preserved, except the old `email_contacts` table is migrated to the shared `contacts` table.
