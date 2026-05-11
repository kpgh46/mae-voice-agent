# Changelog

## 2026-05-11 (2)
- Wrapped `twilio_stream` WebSocket endpoint in try/except with `logger.exception("Call failed")` to log unhandled errors
- Added `.pytest_cache/` to `.gitignore`
- Created `requirements-dev.txt` with pytest==9.0.2 and anyio==4.13.0
- Created `README.md` with project name, description, and setup/run/test instructions

## 2026-05-11
- Project initialized with CLAUDE.md
- Created Python 3.11 venv, requirements.txt with pinned versions (fastapi, uvicorn, httpx, python-dotenv, websockets, pydantic-settings)
- Added .env.example, .gitignore, app/__init__.py
- Added app/config.py (Pydantic Settings reading from .env)
- Added app/main.py with GET /health → {"status": "ok"}
- Added app/api/twilio.py with POST /twilio/incoming returning stub TwiML
- Added app/services/openai_rt.py: connects to OpenAI Realtime WebSocket, waits for session.created, sends session.update with system prompt
- Added tests/test_twilio_webhook.py and tests/test_openai_rt.py
- Added app/services/relay.py: bidirectional audio bridge between Twilio Media Streams WebSocket and OpenAI Realtime WebSocket; two concurrent asyncio tasks (twilio→openai, openai→twilio); cancels the surviving pump and closes the OpenAI connection when either side disconnects
- Added tests/test_relay.py: 7 tests covering both relay directions, disconnect cleanup, OpenAI WebSocket close on exit, and non-audio event filtering
