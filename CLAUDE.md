# Sloane — Quinn Voice Agent

Inbound voice agent named **Sloane** that answers calls from Quinn (CH Robinson's bot) to provide pickup status updates. Quinn calls our Twilio number; audio relays through our FastAPI backend to OpenAI Realtime via WebSocket. When pickup data is needed, the backend calls a separate **Azure Function** (a secure database gateway) that reads PITT OHIO's TMS (internal SQL Server, read-only), and Sloane responds following a standardized script.

## Architecture

- **Backend is in the audio path.** Every audio packet flows through the server: Twilio Media Streams WebSocket in, OpenAI Realtime WebSocket out. Two concurrent WebSocket connections per active call.
- **The app never touches the database directly.** It is internet-facing, so for security it has no SQL access. Pickup lookups go through an Azure Function (`sloane-tms-function`, a separate repo) that lives in the trusted network, holds the DB connection, and exposes only a single read-only "look up one pickup" operation. The app calls it over HTTP via `httpx`.
- **Business logic lives in the app, not the function.** The function returns raw rows (state as a two-letter abbreviation, no computed status). `tms.py` computes the status branch and expands state names.
- **No frontend required.** The agent is entirely server-side. A monitoring dashboard may come later.
- **Transcripts** are archived to Azure Blob Storage (local filesystem in dev). Call metrics can go to Application Insights.
- **Bot-to-bot conversation.** Quinn is a bot with consistent phrasing. Edge cases are TMS data issues (pickup not found, ambiguous status), not unpredictable human speech.

## Tech Stack

Python 3.11+, FastAPI, OpenAI Realtime API (WebSocket), Twilio Media Streams (WebSocket), httpx, uvicorn, azure-storage-blob + azure-identity for transcript archiving. (SQL Server access lives in the separate Azure Function, not in this app — the app has no SQL driver dependency.)

- **Local dev:** OpenAI direct API + Twilio free trial + Azure Function (or `USE_MOCK_TMS=true` for built-in mock data) + local filesystem for transcripts
- **Production:** Azure AI Foundry + Azure Container Apps + Azure Function reading real TMS SQL Server + Azure Blob Storage

## Project Structure

```
app/
  main.py              — FastAPI app, routers, logging, GET /health
  config.py            — Pydantic Settings from env vars
  api/
    twilio.py          — POST /twilio/incoming (TwiML with <Stream>), /ws/twilio WebSocket, signature validation
  services/
    relay.py           — WebSocket bridge: Twilio ↔ OpenAI audio relay, tool-call handling (core of the app)
    openai_rt.py       — OpenAI Realtime session: connect, send prompt, configure audio/voice/tools
    tms.py             — lookup_pickup: calls the Azure Function (or mock), computes status branch, expands state names
    transcripts.py     — Collects conversation events during the call; writes local file or Blob Storage on end
  prompts/
    system.py          — Sloane's full conversation script and branching logic
    tools.py           — Tool schemas (lookup_pickup, transfer_to_agent)
tests/
tools/
  test_bot/            — Simulates Quinn calling Sloane (scripted scenarios)
  eval/                — Deterministic scoring of test-bot transcripts
```

## Commands

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
uvicorn app.main:app --reload           # Dev server
pytest                                   # Tests
docker buildx build --platform linux/amd64 -t mae-voice-agent .   # Build for Azure (amd64)
docker run --env-file .env -p 8000:8000 mae-voice-agent
```

## Call Flow

1. Quinn dials Twilio number → Twilio POSTs `/twilio/incoming` (signature validated)
2. Backend opens WebSocket to OpenAI Realtime with system prompt + tool defs
3. Backend returns TwiML with `<Stream>` → Twilio opens Media Streams WebSocket
4. `relay.py` bridges audio bidirectionally between the two WebSockets
5. Quinn provides pickup number → OpenAI fires `lookup_pickup` tool_call
6. Backend calls the Azure Function over HTTP → function queries TMS → returns raw data → `tms.py` computes branch + expands state → tool_result back to OpenAI
7. Sloane responds per script (pending, no freight, or transfer to a live agent if she can't resolve)
8. Call ends → both WebSockets close → transcript archived (Blob Storage in prod)

## Environment Config

All config via env vars. See `.env.example` for the authoritative list. Never hardcode secrets.

**Secrets (Key Vault in prod):**

- `OPENAI_API_KEY` — OpenAI key (dev); in prod, prefer Managed Identity (see Foundry notes)
- `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` — Twilio credentials (auth token also used for signature validation and transfers)
- `TMS_FUNCTION_KEY` — Azure Function key for authenticating lookups

**Plain config:**

- `OPENAI_BASE_URL` — `https://api.openai.com/v1` (dev) or Azure Foundry endpoint (prod)
- `OPENAI_MODEL` — `gpt-realtime-1.5` default (dev) or Foundry deployment name (prod)
- `WHISPER_MODEL` — `whisper-1` default (dev) or Foundry deployment name (prod)
- `TWILIO_PHONE_NUMBER` — inbound number Quinn dials
- `TRANSFER_PHONE_NUMBER` — live-agent transfer target
- `USE_MOCK_TMS` — `true` uses built-in mock data; `false` calls the Azure Function
- `TMS_FUNCTION_URL` — the Azure Function's URL
- `VALIDATE_TWILIO_SIGNATURE` — `true` in production
- `TRANSCRIPT_BACKEND` — `local` or `blob`
- `TRANSCRIPT_BLOB_ACCOUNT` / `TRANSCRIPT_BLOB_CONTAINER` — blob target in prod
- `AGENT_NAME` / `INBOUND_AGENT_NAME` / `AGENT_VOICE` — agent identity and voice

> Note: `TMS_CONNECTION_STRING` and `AZURE_STORAGE_CONNECTION_STRING` still exist in config with empty defaults but are **unused** (vestigial from before the function gateway and Managed Identity). To be removed in a future PR.

## Gotchas

- **`relay.py` is the hardest part.** It must handle connection drops on either side mid-call, and graceful cleanup when one WebSocket closes.
- **Audio format.** Both Twilio and OpenAI are configured to use mulaw (pcmu), so no transcoding is needed — the relay passes base64-encoded audio through as-is. If the OpenAI audio format is changed, transcoding would be required.
- **Build for amd64.** Macs build ARM images; Azure Container Apps runs amd64. Always `docker buildx build --platform linux/amd64` or the deploy fails with an architecture error.
- **Cold start.** On scale-to-zero plans the first call after idle lags (~30–60s) or fails; retry. Set min replicas = 1 in prod to avoid it.
- **The function reaches the TMS, not the app.** The TMS is on PITT OHIO's internal network. In dev, run the function against a local SQL container (or use `USE_MOCK_TMS=true`). In prod, the _function_ needs network access (private endpoint / VNet) — the app does not.
- **Quinn always opens with the same greeting.** Sloane answers first (she picks up the call) and should not re-introduce herself after Quinn speaks.
- **Status branch order matters.** In `tms.py`: `pkupship_count > 1` → ambiguous rows, returns `tms_error` before any branch is computed (checked first); else COMPLETE + `PUSeqStatus` 56 or 89 → NO_FREIGHT; else COMPLETE + `PUSeqStatus` 2 or 53 → TRANSFER; else → PENDING. The old SCHEDULED/ROLLED split (based on comparing ready date to today) was removed — both are now just PENDING, and Sloane states the date/window without characterizing it as on-time or rescheduled.
- **Transfer execution does not depend on the model calling `transfer_to_agent`.** The Realtime model has been observed to speak the transfer script (`system.py`'s "Say exactly..." line) without ever invoking the `transfer_to_agent` tool — in one case not at all, in another ~27 seconds late after an awkward silence where Sloane and Quinn talked past each other. `relay.py` no longer waits for that tool call: it watches every `response.output_audio_transcript.done` for the transfer line via `TRANSFER_LINE_MARKER` (a plain substring match — `"option 3 to reach an agent"` — not a model judgment) and executes the transfer itself the instant it's heard. A `call_ending` guard (shared with the goodbye/hangup path below) prevents double-ending the call if the tool call also fires. **Coupling risk:** `TRANSFER_LINE_MARKER` must stay a substring of the exact line in `system.py`'s "Transferring to a Live Agent" section — if that wording changes (it already has once) such that the marker no longer appears, the trigger silently stops firing and transfers fall back entirely on the 120s watchdog below. As a last-resort backstop independent of the above, `call_timeout_watchdog` force-transfers after `CALL_TIMEOUT_SECONDS` (120s) if nothing has ended the call by then — bot-to-bot calls with Quinn should be well under a minute, so anything running that long is stuck.
- **A successful call has no `end_call` tool — it hangs up the same way transfers execute.** There's no tool analogous to `transfer_to_agent` for ending a call happily; the design assumes Quinn hangs up after hearing Sloane's goodbye (`system.py`'s Step 7 tells Sloane to go silent after it). When Quinn doesn't hang up promptly, nothing ended the call short of the 120s watchdog — which only knows how to transfer, the wrong outcome for a call that already succeeded (observed live: a resolved pickup lookup sat idle for ~76s after goodbye before being force-transferred to a live agent). Fixed the same way the transfer race was fixed: Step 7's three varied sample closings were collapsed to one exact required line ("Say exactly..."), `relay.py` watches for it via `GOODBYE_LINE_MARKER` (substring `"have a great day"`), and `_begin_hangup()` replaces the live call's TwiML with `<Response><Hangup/></Response>` via the Twilio REST API — same mechanism as `_transfer_call`, not a local WebSocket close. **Why not just close the WebSocket:** the initial TwiML in `twilio.py` is `<Connect><Stream/></Connect><Say>...technical difficulty...</Say>`; under `<Connect>`, a stream disconnect falls through to that `<Say>`, so closing the socket after a successful call would make Quinn hear a technical-difficulty message. **Coupling risk:** same shape as the transfer marker — `GOODBYE_LINE_MARKER` must stay a substring of Step 7's exact closing line, or the trigger silently stops firing and successful calls go back to relying on Quinn hanging up / the watchdog.
- **Foundry session config (open).** The `session.update` in `openai_rt.py` uses a non-standard nested `audio` object (not the flat format in OpenAI docs); top-level `input_audio_transcription` and combined `output_modalities: ["audio", "text"]` were rejected by the current API. When migrating to Azure AI Foundry, re-validate the session config and the auth scheme (Bearer vs api-key vs Managed Identity) and URL construction in `_realtime_url()`. Also re-verify transcript event names (`response.output_audio_transcript.done`, `conversation.item.input_audio_transcription.completed`) via live logging — Foundry may emit different ones.
- **No retry on OpenAI WebSocket drop (open).** If the Realtime WebSocket drops mid-call, the call just ends. A reconnect-and-resume strategy would improve reliability.
- **App Insights alerting not wired up (open).** No custom telemetry is emitted. Add `azure-monitor-opentelemetry` and emit a custom event on call failure so failures surface without active log monitoring.

### Resolved (do not re-flag)

- Twilio signature validation — **implemented**, on by default via `VALIDATE_TWILIO_SIGNATURE`; app fails fast at startup if enabled without a token.
- `transcripts.save()` async — **done**; `save()`/`_save_blob()` are async and awaited in the call teardown.
- Sync TMS HTTP call — **done**; `tms.py` uses async httpx so a lookup no longer blocks the event loop mid-call.
- Tool-call / malformed-response handling — **done**; lookup failures and malformed TMS responses return `tms_error`, which triggers Sloane's transfer-to-agent flow instead of going silent.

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
