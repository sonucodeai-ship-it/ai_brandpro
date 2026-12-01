# AI BrandPlus Assistant V2.2 — ROMA Live Voice

## What this package does

ROMA is a platform-level assistant in the existing FastAPI application. It reuses `app.auth.get_current_user_id`, `app.database.get_db`, the existing AI BrandPlus account/business records, and Campaign services. It does not add an authentication system, duplicate users, a second email sender or a second Campaign worker.

The primary UI starts a bidirectional Gemini Live audio session from the floating launcher. Audio streams from the browser to FastAPI over WebSocket, then to Gemini Live. Spoken audio and transcripts stream back to the browser. The browser does not use Web Speech recognition or speech synthesis for the live experience.

## Current registered tools

### Account and Business Information
- `account.get_profile`
- `business.get_profile`
- `business.prepare_profile_update`

### Campaign Email and Contacts
- `campaign.get_overview`
- `campaign.list_senders`
- `campaign.list_contact_groups`
- `campaign.list_contacts`
- `campaign.list_campaigns`
- `campaign.prepare_add_contact`
- `campaign.prepare_contact_group`
- `campaign.prepare_email_campaign`
- `campaign.prepare_campaign_control`

The registered tool registry remains authoritative. Every read is scoped to the authenticated user's ID. Mutating operations create persisted approval cards. Campaign creation reuses the existing Campaign route/service, revalidates sender ownership and eligible recipients, and queues work for the existing MySQL worker.

## Live voice protocol

- `POST /api/ai-assistant/voice/session-ticket` requires the existing authenticated Bearer token.
- The ticket is a cryptographically random, short-lived, one-use token. Only its SHA-256 hash is stored in `ai_reviewer.ai_assistant_voice_tickets`.
- `WS /api/ai-assistant/voice/live?ticket=...` consumes the one-use ticket and reserves the owner's existing active conversation.
- Browser input is mono PCM16 at 16 kHz, streamed in approximately 20 ms frames. Audio output from Gemini Live is streamed as mono PCM16 at 24 kHz.
- The Live configuration deliberately omits a fixed `language_code`, allowing automatic multilingual language switching. The system instruction strongly requires responding in the language and register the user is actually speaking, including natural Hindi/Indian pronunciation and Hinglish code-switching.
- Automatic activity detection uses a longer silence window and start-of-activity interruption. This lets the user finish a thought while retaining barge-in.
- Live tool calls are mapped to the same allow-listed application registry, audited, and returned as structured tool results. Approval cards are pushed to the UI; tools do not bypass approval.
- User and assistant transcripts are persisted to existing conversation messages. Raw audio is streamed to the configured Gemini service but is not inserted into the application MySQL message tables by this module.

## Configuration

The assistant name comes from `ai_assistant_name` (or `AI_ASSISTANT_NAME`) in backend environment variables. The example value is `ROMA`.

Voice settings:
- `AGENT_GEMINI_LIVE_MODEL`: Gemini Live model identifier; default `gemini-3.8-live`.
- `AGENT_GEMINI_LIVE_VOICE_NAME`: output voice preset; default `Sulafat`.
- `AGENT_LIVE_SESSION_MAX_SECONDS`: maximum live session duration; default 540 seconds.
- `AGENT_LIVE_TICKET_TTL_SECONDS`: one-use ticket lifetime; default 90 seconds.
- `AGENT_LIVE_MAX_AUDIO_CHUNK_BYTES`: inbound frame limit.
- `AI_ASSISTANT_WS_ALLOWED_ORIGINS`: comma-separated exact browser origins. Set this explicitly in production.

Do not pin a language code in `assistant_voice.py`. A pinned language prevents the intended dynamic switching. Accent and conversational register are guided using the system instruction; the voice preset controls the timbre, while pronunciation and language behavior remain model-dependent.

## Database

For an existing V2/V2.1 installation, run only `sql/003_create_ai_assistant_voice_tickets.sql` in `ai_reviewer`. Do not rerun the earlier conversation/action migrations. The campaign database remains `ai_brandplus_bulk` and is not changed by this voice update.
