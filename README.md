# Sloane Voice Agent

Inbound voice agent for PITT OHIO. Sloane answers calls from **Quinn** (CH Robinson's automated bot), looks up freight pickup status, and reports one of three outcomes — pending, no freight, or a transfer to a live agent — following a fixed script. Built on Twilio (telephony) and the OpenAI Realtime API (speech-to-speech).

> **Deploying to production?** See [`Handoff.md`](./Handoff.md) for the full architecture, Azure resources, environment variables, security model, and the Azure AI Foundry adaptation notes. This README is a quick orientation for working on the code locally.

## How it works

### Call flow

1. Quinn dials the Twilio number.
2. Twilio hits `POST /twilio/incoming`; the app returns TwiML telling Twilio to open an audio stream to `/ws/twilio`.
3. The app opens a WebSocket to the OpenAI Realtime API and configures the session.
4. `relay.py` bridges audio bidirectionally between Twilio and OpenAI for the duration of the call.
5. When Quinn provides a pickup number, OpenAI fires a tool call. The relay intercepts it and calls `tms.py`, which fetches the pickup data (see below).
6. Sloane reports the status; if she can't resolve the call, she transfers to a live agent.
7. The call ends and a transcript is saved (local file in dev, Azure Blob Storage in production).

For the full end-to-end walkthrough — branch logic, transfer/hangup mechanics, and transcript archiving — see [`docs/call-lifecycle.md`](./docs/call-lifecycle.md).

### Data lookups (the second repo)

Sloane does **not** query the database directly. When she needs pickup data, `tms.py` makes an HTTP call to a separate **Azure Function** (`sloane-tms-function`), which holds the database connection and returns raw rows. `tms.py` then computes the status branch and expands state abbreviations. This keeps the internet-facing app away from direct database access — see the handoff guide for the security rationale. A `USE_MOCK_TMS=true` flag lets you run without the function, using built-in mock data.

### File by file

| File | Role |
|------|------|
| `app/main.py` | Entry point. Creates the FastAPI app, registers routes, sets up logging. Intentionally thin. |
| `app/config.py` | Pydantic Settings — reads all configuration from environment / `.env` at startup. The `settings` singleton is imported across the app. |
| `app/api/twilio.py` | The `POST /twilio/incoming` webhook (returns TwiML) and the `/ws/twilio` WebSocket (lives for the whole call). Validates the Twilio signature; saves the transcript on call end. |
| `app/services/relay.py` | The heart of the app. Two async loops bridge audio in both directions and intercept OpenAI tool calls. Cleans up both connections when either side drops. |
| `app/services/openai_rt.py` | Opens and configures the OpenAI Realtime WebSocket — system prompt, audio format, voice, tools — and triggers Sloane's opening greeting. |
| `app/services/tms.py` | `lookup_pickup(pkup_nbr)` — calls the Azure Function (or returns mock data when `USE_MOCK_TMS=true`), then computes the status branch and expands state names. |
| `app/services/transcripts.py` | Collects conversation events and writes the transcript (local filesystem or Azure Blob Storage, by config). |
| `app/prompts/system.py` | Sloane's full conversation script and branching logic, in plain English. |
| `app/prompts/tools.py` | The `lookup_pickup` and `transfer_to_agent` tool schemas sent to OpenAI at session start. |

### Key concepts

**Why the app is in the audio path.** Twilio and OpenAI use different audio formats, so something has to sit in the middle and convert. That's also the right place to intercept tool calls.

**Why async matters.** Audio streams continuously while database lookups run and two WebSocket connections are managed at once. Async Python lets all of this happen concurrently without blocking.

**Uvicorn vs FastAPI.** Uvicorn is the web server process — it handles networking and listens on port 8000. FastAPI is the framework — it routes incoming connections to the right functions.

**Session context.** The OpenAI Realtime session holds conversation history for the life of the WebSocket. The system prompt and tool definitions are sent once at session start and persist for the whole call. Each call gets a fresh session.

## Setup

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env   # fill in credentials
```

## Run locally

You need the app reachable from the internet so Twilio can stream audio to it.

```bash
# terminal 1 — the app
uvicorn app.main:app --reload

# terminal 2 — a public tunnel to localhost:8000
cloudflared tunnel --url http://localhost:8000
```

Point your Twilio number's "A call comes in" webhook at `<tunnel-url>/twilio/incoming`, then call the number. Set `VALIDATE_TWILIO_SIGNATURE=false` while using a tunnel.

To exercise the real data path instead of mock data, also run the Azure Function locally against a SQL Server container (see the `sloane-tms-function` repo) and set `USE_MOCK_TMS=false`.

## Test

```bash
pytest
```

Unit tests mock all external services — no API keys or network required.

For end-to-end regression testing, the `tools/test_bot/` tool simulates Quinn calling Sloane, and `tools/eval/` scores the resulting transcripts. See the handoff guide for usage.
