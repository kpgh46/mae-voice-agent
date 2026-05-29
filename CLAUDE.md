# Sloane — Quinn Voice Agent

Inbound voice agent named **Sloane** that answers calls from Quinn (CH Robinson's bot) to provide pickup status updates. Quinn calls our Twilio number, audio relays through our FastAPI backend to OpenAI Realtime via WebSocket. Backend looks up pickup data in PITT OHIO's TMS (internal SQL Server, read-only) and Sloane responds following a standardized script.

## Architecture

- Backend is in the audio path. Every audio packet flows through the server: Twilio Media Streams WebSocket in, OpenAI Realtime WebSocket out. Two concurrent WebSocket connections per active call.
- No frontend required. The agent is entirely server-side. A monitoring dashboard may come later.
- Database is READ-ONLY. We query the TMS SQL Server for pickup data. We never write to it. Call metrics go to Application Insights. Call transcripts are archived to Azure Blob Storage.
- Bot-to-bot conversation. Quinn is a bot with consistent phrasing. Edge cases are TMS data issues (pickup not found, ambiguous status), not unpredictable human speech.

## Tech Stack

Python 3.11+, FastAPI, OpenAI Realtime API (WebSocket), Twilio Media Streams (WebSocket), httpx, uvicorn, pyodbc or pymssql for SQL Server reads, azure-storage-blob for transcript archiving.

- Local dev: OpenAI direct API + Twilio free trial + mock for TMS + local filesystem for transcripts
- Production: Azure AI Foundry + Azure Container Apps + real TMS SQL Server + Azure Blob Storage

## Project Structure

```
app/
  main.py              — FastAPI app, routers, lifespan events
  config.py            — Pydantic Settings from env vars
  api/
    twilio.py          — POST /twilio/incoming webhook, returns TwiML with <Stream>
    calls.py           — Status/health endpoints for future dashboard
  services/
    relay.py           — WebSocket bridge: Twilio ↔ OpenAI audio relay (core of the app)
    openai_rt.py       — OpenAI Realtime session: connect, send prompt, handle events
    tms.py             — Read-only queries against TMS SQL Server
    transcripts.py     — Collects conversation events during call, writes to Blob Storage on end
  prompts/
    system.py          — System prompt text
    tools.py           — Tool schemas (lookup_pickup)
tests/
```

## Commands

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload           # Dev server
pytest                                   # Tests
docker build -t mae-voice-agent .
docker run --env-file .env -p 8000:8000 mae-voice-agent
```

## Call Flow

1. Quinn dials Twilio number → Twilio POSTs /twilio/incoming
2. Backend opens WebSocket to OpenAI Realtime with system prompt + tool defs
3. Backend returns TwiML with `<Stream>` → Twilio opens Media Streams WebSocket
4. relay.py bridges audio bidirectionally between the two WebSockets
5. Quinn provides pickup number → OpenAI fires lookup_pickup tool_call
6. Backend queries TMS SQL Server → returns tool_result to OpenAI
7. Sloane responds per script (rolled/rescheduled, no freight, or scheduled today)
8. Call ends → both WebSockets close → transcript archived to Blob Storage → metrics to App Insights

## Environment Config

All config via env vars. See `.env.example`. Never hardcode secrets.

- `OPENAI_API_KEY` — OpenAI key (dev) or omitted when using Managed Identity (prod)
- `OPENAI_BASE_URL` — `https://api.openai.com/v1` (dev) or Azure Foundry endpoint (prod)
- `OPENAI_MODEL` — `gpt-realtime-1.5` default (dev) or Foundry deployment name (prod)
- `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` — Twilio credentials
- `TWILIO_PHONE_NUMBER` — Inbound number Quinn dials
- `TMS_CONNECTION_STRING` — SQL Server connection string for TMS (prod only, mocked locally)
- `AZURE_STORAGE_CONNECTION_STRING` — Blob Storage for transcript archive (prod only, writes to local filesystem in dev)

## Gotchas

- relay.py is the hardest part. It must handle: audio format conversion between Twilio (mulaw 8kHz) and OpenAI (PCM 16kHz), connection drops on either side mid-call, and graceful cleanup when one WebSocket closes.
- Twilio Media Streams sends audio as base64-encoded mulaw. OpenAI Realtime expects base64-encoded PCM. You may need to transcode.
- The TMS database is on PITT OHIO's internal network. In local dev, mock it. In production, Container Apps needs network access (private endpoint or VPN).
- Quinn always opens with the same greeting. Sloane's system prompt should expect this and not re-introduce.
- Sloane's system prompt includes the full script branching: rolled/rescheduled, no freight, scheduled today. Tool results from TMS determine which branch.
- Transcripts are assembled from OpenAI Realtime conversation events during the call and written to Blob Storage as JSON when the call ends. Organize blobs by date/call ID (e.g. `transcripts/2026-05-05/call-abc123.json`). In local dev, write to a `transcripts/` directory instead of Blob Storage.
- Twilio webhook signature validation is required before production deployment. `/twilio/incoming` currently accepts any request without validating the `X-Twilio-Signature` header. Use `twilio.request_validator.RequestValidator` to validate all inbound webhooks before going live.
- The session.update format in `openai_rt.py` uses a non-standard nested `audio` object (not the flat format in OpenAI docs). When migrating to Azure AI Foundry, re-validate the session config — standard parameters like top-level `input_audio_transcription` and combined `output_modalities: ["audio", "text"]` were rejected by the current API. Also re-verify transcript event types (`response.output_audio_transcript.done`, `conversation.item.input_audio_transcription.completed`) via live logging, as Foundry may emit different event names.
- `transcripts.save()` is synchronous. When swapping to Azure Blob Storage, it must become `async def save()` and be awaited in `twilio.py`'s `finally` block.
- Tool call failures in `relay.py` are logged but the call hangs silently. If `tms.lookup_pickup()` throws an unexpected error, Sloane should tell Quinn something went wrong rather than going silent. Handle this in the `except (KeyError, ValueError)` block in `openai_to_twilio()`.
- No retry logic if the OpenAI WebSocket drops mid-call. Currently the call just ends. A reconnect-and-resume strategy would improve reliability for production traffic.
- Application Insights alerting is not wired up. CLAUDE.md references App Insights as a metrics destination but no integration exists in the codebase. Add `opencensus-ext-azure` or `azure-monitor-opentelemetry` and emit a custom event on call failure so failures surface without requiring active log monitoring.

## Coding Principles

### 1. Think Before Coding
Don't assume. Don't hide confusion. Surface tradeoffs.
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity First
Minimum code that solves the problem. Nothing speculative.
- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.
- Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### 3. Surgical Changes
Touch only what you must. Clean up only your own mess.
When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.
When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.
The test: Every changed line should trace directly to the user's request.

### 4. Goal-Driven Execution
Define success criteria. Loop until verified.
Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"
For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```
