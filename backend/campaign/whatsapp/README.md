# WhatsApp channel (planned)

WhatsApp-specific backend modules belong in this folder and should use the
`whatsapp_` filename prefix, for example `whatsapp_config.py`,
`whatsapp_provider.py`, `whatsapp_schemas.py`, `whatsapp_routes.py` and
`whatsapp_worker.py`.

Reuse shared infrastructure from `campaign.config`, `campaign.database` and
`campaign.security`. Do not create another campaign MySQL pool or duplicate
credential-encryption implementation. No WhatsApp sending implementation is
included in this package.
