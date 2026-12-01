# SMS channel (planned)

SMS-specific backend modules belong in this folder and should use the `sms_`
filename prefix, for example `sms_config.py`, `sms_provider.py`,
`sms_schemas.py`, `sms_routes.py` and `sms_worker.py`.

Reuse shared infrastructure from `campaign.config`, `campaign.database` and
`campaign.security`. Do not create another campaign MySQL pool or duplicate
credential-encryption implementation. No SMS sending implementation is
included in this package.
