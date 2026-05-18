# Changelog

## 2026-05-18
- `tms.py`: replaced abstract mock data with real TMS field names from `pkup` (header) and `pkupship` (detail) tables; `lookup_pickup` now accepts `pkup_nbr: int`; four mock entries cover scheduled today (1001), rolled (1002), no-freight with signature (1003), and no-freight without signature (1004); not-found error returns `pkup_nbr` instead of `pickup_number`
- `tools.py`: renamed tool parameter from `pickup_number` (string) to `pkup_nbr` (integer) to match TMS schema
- `system.py`: updated branching logic to use real field names (`pkup_status`, `pkup_ready_dte`, `pkup_ready_tim`, `pkup_close_tim`, `pkup_made_dte`, `pkup_made_tim`, `PUSeqStatus`, `signature`, `ship_name`, `ship_city`, `ship_state`); rolled branch checks `pkup_status == CURRENT` and future `pkup_ready_dte`; scheduled-today checks `pkup_status == CURRENT` and today's `pkup_ready_dte`; no-freight checks `pkup_status == COMPLETE` and `PUSeqStatus == 89`
- `relay.py`: updated tool call handler to extract `pkup_nbr` (int) instead of `pickup_number` (str)
- `test_tms.py` / `test_relay.py`: updated all assertions and fixtures to match new field names and integer `pkup_nbr`

## 2026-05-11 (3)
- Removed duplicate `realtime_model` setting from config.py; `openai_model` / `OPENAI_MODEL` is the single source of truth; removed `REALTIME_MODEL` from `.env.example`
- Added `extra = "ignore"` to Settings model_config so unrecognized env vars (e.g. `PUBLIC_URL`) don't cause startup failures
- `openai_rt.connect_session`: added 10-second timeout on `session.created` recv via `asyncio.wait_for`; raises `RuntimeError` on timeout with the WebSocket closed cleanly
- `relay`: log exceptions from completed tasks after `asyncio.wait` instead of silently swallowing them
- `test_relay`: removed two unused `received = []` variables; removed dead `side_effect` assignment and orphaned `blocking_receive` function in `test_openai_disconnect_cancels_twilio_pump`
- CLAUDE.md Gotchas: noted Twilio webhook signature validation as a pre-deployment requirement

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
