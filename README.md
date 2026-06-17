# Sloane Voice Agent

Inbound voice agent that answers calls from Quinn (CH Robinson's bot) and provides pickup status updates via Twilio and OpenAI Realtime.

## How it works

### Call flow

1. Quinn dials the Twilio number
2. Twilio hits your server at `/twilio/incoming`
3. Your server tells Twilio to open an audio stream to `/ws/twilio`
4. Your server opens a WebSocket to OpenAI Realtime and configures the session
5. `relay.py` bridges audio bidirectionally between Twilio and OpenAI for the duration of the call
6. When Quinn provides a pickup number, OpenAI fires a tool call — relay intercepts it, queries the TMS database, and feeds the result back to OpenAI
7. Sloane responds based on the data
8. Call ends, transcript is saved

### File by file

**`app/config.py`**
Declares every external dependency the app needs — OpenAI credentials, Twilio credentials, database connection string, Azure Storage connection string. Uses Pydantic Settings, which automatically reads values from the `.env` file at startup. The `settings` object created at the bottom is a singleton imported by the rest of the app.

**`app/main.py`**
The entry point. Creates the FastAPI app, registers the Twilio router, and sets up logging. Intentionally thin — its only job is wiring.

**`app/api/twilio.py`**
Defines two endpoints:

- `POST /twilio/incoming` — the initial webhook Twilio hits when a call comes in. Returns TwiML telling Twilio to open an audio stream to `/ws/twilio`. Quick handshake, exits immediately.
- `WebSocket /ws/twilio` — the persistent connection that lives for the entire call. Opens a connection to OpenAI, then calls `relay()` with both WebSocket connections. Saves the transcript when the call ends regardless of how it ends.

**`app/services/relay.py`**
The heart of the app. Every audio packet flows through this file. Runs two async loops simultaneously — one forwarding Quinn's audio to OpenAI, one forwarding Sloane's audio back to Twilio. Also intercepts OpenAI tool call events, queries the TMS database, and feeds results back to OpenAI. If either side disconnects, the other loop is cancelled and everything closes cleanly.

**`app/services/openai_rt.py`**
Opens the WebSocket connection to OpenAI Realtime and configures the session. Sends the system prompt, audio format settings, voice selection, and tool definitions once at session start. Triggers Sloane's opening greeting immediately after setup.

**`app/services/tms.py`**
Provides `lookup_pickup(pkup_nbr)` — the only database function relay ever calls. In production this queries PITT OHIO's TMS SQL Server. Currently returns hardcoded mock data covering different scenarios (scheduled today, scheduled tomorrow, completed).

**`app/prompts/system.py`**
Sloane's instructions. Defines the full conversation script — greeting, how to ask for the pickup number, how to confirm the shipper, how to interpret tool results, how to close the call. All branching logic lives here in plain English. OpenAI executes it.

**`app/prompts/tools.py`**
Defines the `lookup_pickup` tool schema sent to OpenAI during session setup. This is how OpenAI knows it can request a database lookup mid-conversation.

### Key concepts

**Why the app is in the audio path:** Twilio and OpenAI use different audio formats. Something has to sit in the middle and convert. That also happens to be the right place to intercept tool calls.

**Why async matters:** Audio is streaming continuously while database queries are running and both WebSocket connections are being managed simultaneously. Async Python lets all of this happen concurrently without blocking.

**Uvicorn vs FastAPI:** Uvicorn is the web server process — it handles networking and listens on port 8000. FastAPI is the framework — it routes incoming connections to the right functions.

**The session context:** OpenAI Realtime maintains conversation history for the duration of the WebSocket session. The system prompt and tool definitions are sent once at session start and persist for the entire call. Each new call gets a fresh session.

## Setup

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env   # fill in credentials

```

## Run

```bash
uvicorn app.main:app --reload
mae-voice-agent % cloudflared tunnel --url http://localhost:8000
```

## Test

```bash
pytest
```

##

Setup Note 5/11: set env variables.
Run cloudflared tunnel --url http://localhost:8000 from project root in terminal
uvicorn app.main:app --reload from project root
call 19015894446 from cell phone.
