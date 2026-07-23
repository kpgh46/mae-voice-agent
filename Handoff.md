# Sloane Voice Agent — Deployment & Handoff Guide

---

## 1. Overview

Sloane is an inbound voice agent for PITT OHIO. She answers calls from **Quinn**, an automated bot operated by CH Robinson that calls to check on freight pickup status. Quinn provides a pickup number; Sloane looks it up and reports one of three outcomes — **pending**, **no freight**, or a **transfer** to a live agent — following a fixed script. It is a bot-to-bot conversation, so phrasing is predictable.

The conversation is voice, in real time. Audio flows over the phone network through Twilio, into the application, and to OpenAI's Realtime API (Azure AI Foundry in production), which powers the speech-to-speech conversation. When Sloane needs pickup data, the application calls a separate Azure Function that queries the TMS database and returns the data.

If Sloane cannot resolve the caller's issue (pickup not found after retry, shipper mismatch, TMS error), she transfers the call to a live PITT OHIO agent via Twilio's REST API.

---

## 2. Architecture

### Components and flow

1. Quinn calls a Twilio phone number.
2. Twilio hits the application's webhook (`POST /twilio/incoming`) and is told (via TwiML) to stream the call audio over a WebSocket.
3. The application (Sloane) holds two WebSocket connections per call: one to Twilio (`/ws/twilio`, the audio), one to the OpenAI Realtime model. It relays audio between them.
4. When Sloane needs pickup data, the backend calls the **Azure Function** over HTTP, which queries the **TMS SQL Server** and returns raw data. The application computes the status branch (pending / no freight / transfer) and expands state abbreviations before handing the result to the model.
5. If Sloane needs to transfer the call, she uses the Twilio REST API to update the call with a `<Dial>` TwiML, redirecting Quinn to a live agent queue.
6. At the end of the call, a transcript is written to **Azure Blob Storage** (or local filesystem in dev).
7. A `GET /health` endpoint returns `{"status": "ok"}` — use this for Container Apps health probes.

### Key architecture decisions (and why)

**Azure Container Apps, not App Service.**
The app holds long-lived WebSocket connections and benefits from scale-to-zero and revision-based deployments. Container Apps is the better fit for a containerized, WebSocket-based, bursty-traffic workload and is where Microsoft is investing. (We originally considered App Service; Container Apps won on fit.) App Service could work if there's a strong organizational reason, but the container is portable either way — switching is reconfiguration, not a rewrite.

**The application is in the audio path.**
Unlike a browser-WebRTC design, the backend relays every audio packet (Twilio Media Streams WebSocket ↔ Realtime WebSocket). This means Container Apps must support WebSockets, and the relay's reliability and latency matter.

**Azure Function as a secure database gateway.**
The app is external-facing (it takes calls from the internet). For security, it must **not** have direct SQL access to the TMS. Instead it calls an Azure Function that lives in the trusted network, holds the DB connection, and exposes only a single narrow operation (look up one pickup). If the app were compromised, an attacker gets a "look up one pickup" endpoint, not a database connection string. This was a hard requirement from the security side.

**Business logic lives in the app, not the function.**
The function returns raw database rows (state as a two-letter abbreviation, no computed status). The app's `tms.py` computes the branch (pending / no-freight / transfer) and expands the state name. The function stays deliberately dumb — minimal attack surface, easy to trust.

**Audio gating in the relay.**
While Sloane is speaking, Quinn's inbound audio is dropped to prevent overlapping speech from polluting Sloane's context. The relay tracks a `sloane_speaking` flag based on audio-delta and `response.done` events, and clears the input audio buffer after each Sloane response.

---

## 3. The two deliverables

This is **two separate projects / repos**, deployed independently:

| Project               | Role                                  | Deploys to           |
| --------------------- | ------------------------------------- | -------------------- |
| `mae-voice-agent`     | Sloane — the FastAPI application      | Azure Container Apps |
| `sloane-tms-function` | The Azure Function (database gateway) | Azure Function App   |

> The repo/image is named `mae-voice-agent` for historical reasons; the agent is "Sloane."

They communicate over HTTP. Sloane holds the function's URL and function key in config. The function's only job: receive a pickup number, query the TMS, return JSON.

---

## 4. Azure resources to create

All can live in one resource group. Some may plug into existing PITT OHIO infrastructure (noted).

| Resource                                 | Purpose                                                           | Notes                                                                                                                                                                                                      |
| ---------------------------------------- | ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Azure Container Registry                 | Stores the Sloane container image                                 | Basic tier is fine. Or use an existing registry.                                                                                                                                                           |
| Azure Container Apps (+ environment)     | Runs Sloane                                                       | Needs WebSocket support (default), ingress enabled, target port **8000**. Configure the health probe to `GET /health`. Consider **min replicas = 1** to avoid cold-start lag on the first call after idle. |
| Azure Key Vault                          | Stores secrets (OpenAI/Foundry creds, Twilio token, function key) | Use **RBAC** permission model. May use an existing vault.                                                                                                                                                  |
| Azure Function App (+ storage)           | Runs the TMS gateway function                                     | Flex Consumption plan, Linux, Python 3.11. Needs network access to the TMS SQL Server (see networking note).                                                                                               |
| Azure Blob Storage account (+ container) | Transcript archive                                                | Container named `transcripts`. Cool access tier is cheaper for write-once/read-rarely. May use existing storage.                                                                                           |
| Azure AI Foundry (OpenAI Realtime)       | The voice model                                                   | See §6 — this is **not** a drop-in for OpenAI direct. Two deployments needed: a Realtime model and a Whisper model (for input transcription).                                                              |
| Application Insights                     | Logs / metrics                                                    | Created with the Function App; also attach to Container Apps. Important — it's the main visibility into live calls.                                                                                        |

### Networking note

The Function App must reach the **internal TMS SQL Server**. This requires VNet integration / a private endpoint / appropriate routing into the PITT OHIO network. This is the main infrastructure task that depends on existing company networking. The application (Sloane) does **not** need DB network access — only the function does.

---

## 5. Environment variables & secrets

### Sloane (`mae-voice-agent`)

The authoritative list is in `.env.example` and `app/config.py`.

**Secrets — store in Key Vault, reference from the container app:**

| Variable             | Purpose                                                            |
| -------------------- | ------------------------------------------------------------------ |
| `OPENAI_API_KEY`     | The Realtime/Foundry credential (or use Managed Identity — see §6) |
| `TWILIO_AUTH_TOKEN`  | Used for both signature validation and REST API calls (transfers)  |
| `TWILIO_ACCOUNT_SID` | Twilio account identifier                                          |
| `TMS_FUNCTION_KEY`   | The Azure Function key for authenticating TMS lookups              |

**Plain config — container app env vars:**

| Variable                    | Purpose                                                                                                                       |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `OPENAI_BASE_URL`           | Set to the Foundry endpoint in production                                                                                     |
| `OPENAI_MODEL`              | The Foundry **deployment name** (not an OpenAI model ID)                                                                      |
| `WHISPER_MODEL`             | The Foundry **deployment name** for Whisper transcription (defaults to `whisper-1` for OpenAI direct; will differ in Foundry) |
| `TWILIO_PHONE_NUMBER`       | The number Quinn calls                                                                                                        |
| `TRANSFER_PHONE_NUMBER`     | Where calls transfer to a live agent when Sloane can't resolve the issue                                                      |
| `USE_MOCK_TMS`              | Set to `false` in production (uses the real Azure Function)                                                                   |
| `TMS_FUNCTION_URL`          | The deployed function's URL (e.g. `https://<func-app>.azurewebsites.net/api/lookup_pickup`)                                   |
| `VALIDATE_TWILIO_SIGNATURE` | Keep `true` in production                                                                                                     |
| `TRANSCRIPT_BACKEND`        | Set to `blob` in production (`local` writes to filesystem)                                                                    |
| `TRANSCRIPT_BLOB_ACCOUNT`   | The storage account name (e.g. `sloanetranscripts`)                                                                           |
| `TRANSCRIPT_BLOB_CONTAINER` | Blob container name (default: `transcripts`)                                                                                  |
| `TRANSCRIPT_DIR`            | Local filesystem directory for transcripts when `TRANSCRIPT_BACKEND=local` (default: `transcripts`)                           |
| `AGENT_NAME`                | Sloane's name as spoken in the greeting (default: `Sloane`)                                                                   |
| `INBOUND_AGENT_NAME`        | The caller's name used in the system prompt (default: `Quinn`)                                                                |
| `AGENT_VOICE`               | OpenAI TTS voice (default: `alloy`)                                                                                           |

**Not needed in production** — vestigial from early development, still in config with empty defaults:

- `TMS_CONNECTION_STRING` — was for direct SQL access before the function gateway existed. Unused by the app.
- `AZURE_STORAGE_CONNECTION_STRING` — was for blob access before switching to `DefaultAzureCredential`. Unused by the app.

> These two will be cleaned from `.env.example` and `config.py` in a future PR.

### Function (`sloane-tms-function`)

| Variable                  | Purpose                                                                                        |
| ------------------------- | ---------------------------------------------------------------------------------------------- |
| `DB_SERVER`               | The TMS SQL Server host                                                                        |
| `DB_NAME`                 | The database name                                                                              |
| `DB_USER` / `DB_PASSWORD` | DB credentials (store securely; consider Key Vault or Managed Identity to the DB if supported) |

See each project's `.env.example` for the authoritative list.

---

## 6. Known production adaptations required

> **These are changes only the production team can make and test, because dev was built against OpenAI's direct API and could not reach Azure AI Foundry.**

The OpenAI Realtime connection logic in `app/services/openai_rt.py` (and mirrored in `tools/test_bot/caller.py`) assumes **OpenAI's direct API format**. Azure AI Foundry differs in ways that will cause silent auth/connection failures if not addressed:

1. **Authentication scheme.** The code sends `Authorization: Bearer <key>`. Foundry uses an `api-key` header, or — preferably — Managed Identity via `DefaultAzureCredential` (no key at all). This must be adapted to your Foundry auth model.

2. **URL construction.** The code builds `wss://<base>/realtime?model=<model>` (OpenAI's format). Foundry uses a different path and query structure (e.g. `/openai/realtime?api-version=<version>&deployment=<deployment>`). Setting `OPENAI_BASE_URL` alone is **not** sufficient; the path construction in `_realtime_url()` needs updating.

3. **Model / deployment names.** `OPENAI_MODEL` and `WHISPER_MODEL` must be set to your Foundry **deployment names**, which differ from OpenAI model IDs.

4. **Session config format.** The `session.update` payload uses a non-standard nested `audio` object (see the `NOTE` comment in `openai_rt.py`). The flat format shown in OpenAI's docs was rejected by the live API at time of development. Foundry may accept a different format — re-validate against your deployment.

5. **Transcript event types.** The app relies on specific event names to capture the conversation transcript: `conversation.item.input_audio_transcription.completed` (Quinn's speech), `response.output_audio_transcript.done` (Sloane's speech), and `response.function_call_arguments.done` (tool calls). Foundry may emit different event names — verify via live logging.

> **Recommendation:** introduce a provider switch (e.g. `API_PROVIDER=foundry`) that selects the correct auth header, URL format, and session config, then verify against your Foundry deployment. This was intentionally left to you since it can only be validated in an environment with Foundry access.

**The seam exists, the implementation doesn't.** `app/config.py` already has an `api_provider` setting (`API_PROVIDER` env var, default `"openai"`). Setting it to `"foundry"` currently just raises `NotImplementedError` at the top of `connect_session()` in `openai_rt.py`, pointing back here — this is deliberate: writing the actual Foundry auth/URL/session-config logic without a live deployment to test against would just be guessing, and guessed code that "looks done" is worse than an explicit gap. When you have Foundry access, replace that `raise` with the real implementation (auth header, `_realtime_url()`, and session config as needed per the 5 points above), verify live, and update this section.

---

## 7. Security notes

- **Twilio signature validation** is implemented and on by default (`VALIDATE_TWILIO_SIGNATURE=true`). It rejects any request to `/twilio/incoming` that isn't genuinely from Twilio, verified via the Twilio auth token. **The app fails fast at startup** if `VALIDATE_TWILIO_SIGNATURE=true` but no `TWILIO_AUTH_TOKEN` is set — this is intentional, to avoid a silent 403 on every call with no obvious cause.

- **Host resolution (fixed).** Both the signature-validation URL and the `<Stream>` WebSocket URL resolve the host via `x-forwarded-host`, falling back to `host`. (Earlier versions resolved the stream URL from `host` only, which could diverge from the validated URL behind a proxy that rewrites `Host` — this asymmetry has been removed.)

- **Managed Identity everywhere possible.** In dev, the container app's identity reads Key Vault and writes Blob Storage with no stored credentials. Replicate this: grant the production container app's identity the **Key Vault Secrets User** role on the vault and **Storage Blob Data Contributor** on the transcript storage account.

- **The database gateway is read-only by design.** The function only reads (looks up pickups). It should never be granted write access to the TMS.

- **Container runs as non-root.** The Dockerfile creates a system user (`appuser`) and switches to it before the app starts.

---

## 8. The database

The function queries **two tables, joined on `pkup_nbr`**:

- **`pkup`** — pickup header: `pkup_nbr`, `pkup_status`, `pkup_ready_dte`, `pkup_ready_tim`, `pkup_close_tim`, `pkup_made_dte`, `pkup_made_tim`, `ship_name`, `ship_city`, `ship_state`
- **`pkupship`** — shipment detail: `PUSeqStatus`, `signature`, and `pkupship_count` (the number of `pkupship` rows joined to this pickup)

The query (parameterized by pickup number) is in `function_app.py` in the function repo.

### Status logic (applied in `tms.py`, evaluated in this exact order — first match wins)

1. `pkupship_count > 1` → **ambiguous** — multiple shipment rows mean `PUSeqStatus`/`signature` in the flat record came from an arbitrary row and can't be trusted, so this is checked before any branch is computed. Routes to the `tms_error` path (same error value malformed data uses below), which triggers a transfer.
2. `pkup_status = COMPLETE` **and** `PUSeqStatus` is 56 or 89 → **NO_FREIGHT** (uses `signature`; if null, Sloane says "we do not have additional information noted")
3. `pkup_status = COMPLETE` **and** `PUSeqStatus` is 2 or 53 → **TRANSFER** (a picked-up or duplicate-order pickup CH Robinson is still chasing is a discrepancy for a human to trace — Sloane doesn't describe it, she transfers immediately)
4. Anything else → **PENDING** (Sloane states the ready date/window plainly, without characterizing it as on-time or rescheduled)

> **Note:** the old SCHEDULED/ROLLED split (comparing ready date to today) has been removed — both are now just PENDING. Order matters: the ambiguity check runs first, then NO_FREIGHT, then TRANSFER; everything else falls through to PENDING by design.

State abbreviations (e.g. "PA" → "Pennsylvania") are expanded by `tms.py` before handing data to the model, so Sloane speaks full state names.

If the function returns malformed data (invalid JSON, an unexpected schema, or a missing field), `tms.py` routes it to the same `tms_error` path rather than crashing — which triggers Sloane's transfer-to-agent flow. This guards against differences between the dev mock/seed data and the real TMS responses.

A dev `schema.sql` exists in the function repo that creates these tables and seeds sample rows for local SQL Server. In production the function points at the real TMS — only the connection config changes; the query is the same.

---

## 9. Call transfer

Sloane can transfer calls to a live agent when she cannot resolve the issue. Transfer conditions (defined in the system prompt):

- The tool result's `branch` is "TRANSFER" (immediate — she skips shipper confirmation entirely for this branch, see §8)
- The tool result contains an `error` of "tms_error" — TMS lookup error or ambiguous pickup data (immediate)
- Pickup not found after a second failed lookup (one retry given first)
- Quinn rejects the shipper name after Sloane has already re-confirmed once (one retry given first)
- Quinn presses for a follow-up after both fixed follow-up answers (general / specific-why) have already been given, or repeats a category she's already gotten an answer for (immediate)

When transferring, Sloane says _"I'm going to route you to our main menu — please select Option 3 to reach an agent who can help,"_ then the backend uses the Twilio REST API to update the live call with `<Dial>` TwiML pointing at `TRANSFER_PHONE_NUMBER`. Before that, the relay sends a Twilio `mark` after the transfer audio and waits for Twilio to echo it back, confirming the audio actually finished playing — not a fixed delay. If the echo never arrives (e.g. the call is already disconnecting), a `TRANSFER_MARK_TIMEOUT_SECONDS` (10s) cap in `relay.py` prevents waiting forever. The same mechanism ends a successful call: it hangs up via the same Twilio REST API (`<Hangup/>` TwiML) after Sloane's goodbye line, once its own mark is echoed back.

---

## 10. Call recording

Call recording is **already enabled** in the TwiML response. The `<Start><Recording/></Start>` element in `twilio.py` tells Twilio to record the call audio. This requires a paid Twilio account.

- If recordings are **not** wanted, remove this element from the TwiML.
- If they **are** wanted, note that Twilio stores recordings on their infrastructure — configure retention and access policies per your compliance requirements.

This is separate from the text transcripts, which are assembled from OpenAI Realtime events and stored in Blob Storage.

---

## 11. Deferred items & recommendations

- **Cold start.** On scale-to-zero plans, the first call after idle lags (~30–60s) or fails; the caller should retry. For production, set **minimum replicas = 1** on Container Apps (and consider always-ready on the Function) to keep instances warm. Costs more, eliminates cold starts.

- **No reconnect on OpenAI WebSocket drop.** If the Realtime WebSocket disconnects mid-call, the call simply ends. A reconnect-and-resume strategy would improve reliability under production traffic.

- **Terraform.** Infrastructure was created manually in dev. Codifying it as Terraform would make this deployment repeatable and reviewable — recommended for production.

- **Blob URL suffix.** The transcript code uses `.blob.core.windows.net` (Azure public cloud). If deploying to a sovereign cloud, this suffix differs.

- **Turn-detection / transfer timing.** `semantic_vad` eagerness (`high`) and `TRANSFER_MARK_TIMEOUT_SECONDS` (10s, the fallback cap on waiting for Twilio's playback-confirmation mark) are tuned values in code, not config. Adjust if call behavior needs it.

- **Application Insights integration.** App Insights is listed as a resource but no custom telemetry is wired up in the app code. Container Apps will provide basic request/log telemetry. For deeper call-level metrics (failure rates, duration distributions), add `azure-monitor-opentelemetry` and emit custom events.

---

## 12. Test & eval tooling

The repo includes two tools for regression testing.

### Test bot (`tools/test_bot/`)

Simulates Quinn placing a call to Sloane. It spins up a second OpenAI Realtime session (acting as Quinn), places an outbound Twilio call to Sloane's number, and follows a scripted scenario. Requires a second Twilio number (`TEST_BOT_TWILIO_NUMBER`) and a public tunnel (`TEST_BOT_HOST`).

```bash
python tools/test_bot/caller.py --scenario pending_pickup
```

Nine scenarios exist in `tools/test_bot/scenarios/`: `pending_pickup`, `happy_path_no_freight`, `transfer_complete`, `ambiguous_pickup`, `pickup_not_found`, `wrong_shipper`, `off_script`, `follow_up_questions`, `follow_up_transfer`. Results are saved as JSON in `tools/test_bot/results/`.

### Eval suite (`tools/eval/`)

Scores test bot results against expected outcomes using deterministic string matching — no LLM calls. Checks are grouped into categories: **critical** (no errors, tool call fired), **data** (correct shipper/city/state/times), **conversation** (greeting, farewell, duration), and **business** (correct branch, no wrong-branch language, 12-hour times).

```bash
# Evaluate a single result:
python tools/eval/evaluate.py --result tools/test_bot/results/happy_path_rolled_20260528_123045.json

# Run the full suite (evaluates the latest result for each scenario):
python tools/eval/run_suite.py
```

Both are useful after prompt changes, model upgrades, or Foundry migration to verify Sloane still follows the script correctly.

---

## 13. Running locally (for development)

1. Start SQL Server in a container and seed it with `schema.sql` (see the function repo).
2. Run the function locally: `func start` (connects to the local SQL container via `local.settings.json`).
3. Run Sloane: `uvicorn app.main:app --reload`, with `USE_MOCK_TMS=false` and `TMS_FUNCTION_URL=http://localhost:7071/api/lookup_pickup`. Or set `USE_MOCK_TMS=true` to skip the function entirely and use built-in mock data (four pickups covering all three branches).
4. Expose Sloane to the internet for Twilio with a tunnel (e.g. `cloudflared tunnel --url http://localhost:8000`), and point the Twilio number's webhook at `<tunnel-url>/twilio/incoming`. Set `VALIDATE_TWILIO_SIGNATURE=false` when using tunnels where the URL may not match what Twilio signed.
5. Call the Twilio number, or use the test bot (`tools/test_bot`) to simulate Quinn.
6. Transcripts are written to the local `transcripts/` directory (configurable via `TRANSCRIPT_DIR`, default `transcripts`).

### Unit tests

```bash
pytest
```

Tests cover the TMS lookup logic, relay behavior, transcript collection, OpenAI session setup, and Twilio webhook validation. No external services or API keys required — everything is mocked.
