# Changelog

## Unreleased

### Changed
- `whisper-1` transcription model name is now configurable via `WHISPER_MODEL` env var (default: `whisper-1`). Added `whisper_model` to `app/config.py` and `WHISPER_MODEL` to `.env.example`. Updated `app/services/openai_rt.py` and `tools/test_bot/caller.py` to read from config instead of hardcoding. Required for Azure AI Foundry where the Whisper deployment name differs from the OpenAI model ID.

### Added
- Azure Blob Storage backend for transcript archiving. Set `TRANSCRIPT_BACKEND=blob` to write transcripts to Azure Blob Storage using `DefaultAzureCredential` (Managed Identity). Blob path mirrors local structure: `{date}/{call_id}.json` within the configured container. Local filesystem remains the default (`TRANSCRIPT_BACKEND=local`).
- `TRANSCRIPT_BACKEND`, `TRANSCRIPT_BLOB_ACCOUNT`, `TRANSCRIPT_BLOB_CONTAINER` config vars in `app/config.py` and `.env.example`.
- `azure-storage-blob` and `azure-identity` added to `requirements.txt`.
- `tests/test_transcripts.py` — 3 new tests: blob mode uploads correctly (mocked Azure SDK), blob write failure is non-fatal, local mode still works when backend is explicitly set.

### Added
- Twilio webhook signature validation on `/twilio/incoming` using `twilio.request_validator.RequestValidator`. Rejects requests with invalid or missing `X-Twilio-Signature` with HTTP 403 before any work is done. Reconstructs the public URL from `X-Forwarded-Host` / `Host` headers so validation works behind Cloudflare and Azure proxies.
- `VALIDATE_TWILIO_SIGNATURE` config flag (default `true`) in `app/config.py` and `.env.example`. When `false`, validation is skipped with a logged warning — useful for local dev.
- `python-multipart` added to `requirements.txt` (required by FastAPI for form data parsing).
- `tests/test_twilio_webhook.py` — 5 new tests: valid signature accepted, invalid signature rejected, missing signature rejected, validation disabled skips check, `X-Forwarded-Host` used for URL reconstruction.

### Changed
- `app/services/tms.py` — `lookup_pickup` now calls a TMS Azure Function over HTTP (via `httpx`) when `USE_MOCK_TMS` is `false`. The function returns raw TMS data; existing post-processing (`_compute_branch`, `_STATE_NAMES` expansion) still runs locally. On 404 returns `not_found`; on timeout/connection error/non-200 returns `tms_error` (triggers Sloane's transfer-to-agent path). When `USE_MOCK_TMS` is `true` (default), the existing hardcoded mock data is used unchanged.
- `app/config.py` — added `TMS_FUNCTION_URL`, `TMS_FUNCTION_KEY`, and `USE_MOCK_TMS` settings.
- `.env.example` — added `USE_MOCK_TMS`, `TMS_FUNCTION_URL`, `TMS_FUNCTION_KEY`.
- `tests/test_tms.py` — added HTTP-mode tests (successful lookup with post-processing, 404, server error, timeout, connection error) alongside existing mock-mode tests.

### Added
- `Dockerfile` — production container image based on `python:3.11-slim`. Installs dependencies in a separate cached layer, creates a non-root `appuser`, copies only `app/`, exposes port 8000, and starts uvicorn bound to `0.0.0.0` without `--reload`. No SQL Server drivers included — those will be added when the real TMS integration is wired up.
- `.dockerignore` — excludes `.env`, `.venv`, `__pycache__`, `*.pyc`, `tools/`, `tests/`, `transcripts/`, `.git/`, `.pytest_cache/`, and `docs/` from the Docker build context.

### Changed
- `app/config.py` — added `TRANSCRIPT_DIR` setting (default: `"transcripts"`) so the transcript output path is configurable via env var without rebuilding the image.
- `app/services/transcripts.py` — `TranscriptCollector.__init__` now accepts `transcript_dir` (default `"transcripts"`); `save()` uses it instead of the hardcoded path. `save()` is now wrapped in try/except — a write failure logs a warning and returns rather than crashing the call.
- `app/api/twilio.py` — passes `settings.transcript_dir` when constructing `TranscriptCollector`.
- `Dockerfile` — creates `/app/transcripts` and grants ownership to `appuser` (while still root) so transcript writes succeed in the container.
- `tests/test_transcripts.py` — added `test_save_failure_is_non_fatal`: verifies that a blocked write path logs a warning instead of raising.

---

### Added
- `tools/eval/` — deterministic regression suite that verifies voice agent behavior against expected outcomes without LLM calls.
  - `tools/eval/expected.py` — ground-truth dict mapping each scenario name to its expected TMS data (pickup number, branch, shipper, city, state, time window or signature). Each scenario now includes a `transfer_expected` flag (`True` for `wrong_shipper` and `pickup_not_found`, `False` for all others). Values sourced from `app/services/tms.py` mock data.
  - `tools/eval/evaluate.py` — evaluates a single result JSON across four check categories: CRITICAL (no errors, tool call fired, correct pickup number, no unexpected transfer for non-transfer scenarios), DATA (shipper/city/state/time window or signature match), CONVERSATION (greeting, asked for number, clean ending, no goodbye loop, duration), and BUSINESS (correct branch taken, no wrong-branch language, 12-hour time format; transfer scenarios additionally check that the transfer preamble was delivered and the transfer tool call fired). Prints a detailed scorecard with per-check pass/fail. Exit code 1 on any failure.
  - `tools/eval/run_suite.py` — finds the most recent result file per scenario in `tools/test_bot/results/`, runs evaluate on each, and prints a per-scenario summary table plus aggregate statistics.
  - Run single scenario: `python tools/eval/evaluate.py --result tools/test_bot/results/happy_path_rolled_20260528_123045.json`
  - Run full suite: `python tools/eval/run_suite.py`

### Added
- Call transfer capability — when Sloane cannot resolve a request she says "Let me connect you with one of our agents who can help" and calls the `transfer_to_agent` tool, which uses the Twilio REST API to redirect the active call to `TRANSFER_PHONE_NUMBER` and closes the OpenAI WebSocket cleanly. Transfer is triggered on: second failed pickup lookup, shipper mismatch after re-confirmation, TMS error response, or Quinn pressing on a question with no available data. `TRANSFER_PHONE_NUMBER` added to `app/config.py` and `.env.example`. `twilio>=9.0.0` added to `requirements.txt` (was previously only in `requirements-dev.txt`).
- `tests/test_relay.py` — `test_transfer_to_agent_calls_twilio_and_closes_openai` verifies that a `transfer_to_agent` tool call invokes `_transfer_call` with the correct call SID and transfer number, then closes the OpenAI WebSocket.

### Changed
- `app/services/relay.py` — extracts `callSid` from the Twilio start event alongside `streamSid`; handles `transfer_to_agent` tool call by calling `_transfer_call` and returning from `openai_to_twilio`. Added module-level `_transfer_call` async helper (wraps synchronous Twilio REST call with `asyncio.to_thread`).
- `app/prompts/system.py` — added "Transferring to a Live Agent" section defining the four transfer triggers and the required pre-transfer line.
- `app/prompts/tools.py` — added `transfer_to_agent` function tool with no parameters.

---

### Added
- `tools/test_bot/` — Quinn test bot that simulates an inbound call from CH Robinson's bot for automated end-to-end testing. Places an outbound Twilio call to Sloane's number, runs an OpenAI Realtime session as Quinn following a scenario script, relays audio via Twilio, and saves a transcript to `tools/test_bot/results/`. Run with `python tools/test_bot/caller.py --scenario <name>` from the project root. Requires `TEST_BOT_TWILIO_NUMBER` and `TEST_BOT_HOST` in `.env`; for local dev run `cloudflared tunnel --url http://localhost:8001` to get a public URL for `TEST_BOT_HOST`. `twilio` added to `requirements-dev.txt`.
- `tools/test_bot/scenarios/` — Six scenario scripts: `happy_path_rolled`, `happy_path_no_freight`, `happy_path_scheduled`, `pickup_not_found`, `wrong_shipper`, `off_script`.

### Changed
- `tools/test_bot/scenarios/wrong_shipper.txt` — Quinn now denies the shipper name twice (first denial → Sloane asks to re-confirm pickup number → Quinn reconfirms 1001 → Sloane re-presents the same shipper → Quinn denies again), deterministically triggering the transfer path rather than relying on off-script behavior after a single denial.

### Changed
- `app/api/twilio.py` — added `<Start><Recording/>` to the TwiML response before `<Connect><Stream>` so Twilio records each call; recordings appear in the Twilio console under the call SID.
- `tools/test_bot/scenarios/` — corrected pickup numbers in all three happy path scenarios: `happy_path_scheduled` now uses 1001 (CURRENT/today), `happy_path_rolled` now uses 1002 (CURRENT/future date), `happy_path_no_freight` now uses 1003 (COMPLETE/status 89). Previously each scenario was using the wrong pickup and hitting the wrong business rule branch.
- `app/services/tms.py` — changed pickup 1002's `pkup_ready_dte` from yesterday to tomorrow so it correctly represents a rolled pickup rescheduled to a future date, matching the system prompt's rolled branch condition.
- `tools/test_bot/caller.py` — fixed Quinn's relay to forward all Twilio tracks to OpenAI (not just non-inbound) so Sloane's audio reaches Quinn's session regardless of track naming. Changed TwiML from `<Start><Stream track="both_tracks">` to `<Connect><Stream>` for bidirectional audio. Replaced broken `turn_detection` session config (API rejects it in all positions) with audio-energy-based silence detection using G.711 μ-law segment bits; the relay now commits Quinn's input buffer and fires `response.create` after 1.5 s of post-speech silence. Added goodbye-loop detection: when Sloane says goodbye or "have a great day" after Quinn has already said goodbye, the relay exits immediately. Simplified goodbye detection to trigger on Sloane's farewell alone (no longer requires Quinn to have said goodbye first); relay waits 5 seconds after Sloane's goodbye before closing so the call ends cleanly.
- `app/prompts/system.py` — added closing instruction: after saying goodbye, Sloane must not respond to any further audio. Added language instruction to always express times in 12-hour AM/PM format (e.g. "9 AM", "3:30 PM"). Strengthened Step 4 shipper confirmation: Sloane must receive an explicit affirmative from Quinn before delivering status; audio that arrived while Sloane was speaking does not count as confirmation.
- `app/services/relay.py` — added barge-in suppression: Quinn's inbound audio is dropped while Sloane is actively outputting audio (`response.output_audio.delta` through `response.done`), and the input buffer is cleared when Sloane finishes speaking. Prevents overlapping caller speech from polluting Sloane's context and causing premature step advancement.
- `app/services/openai_rt.py` — added `transcription: {model: "whisper-1"}` inside `audio.input` to enable Quinn's speech transcription.
- `app/services/transcripts.py` — corrected captured event types to match actual OpenAI Realtime API events: `conversation.item.input_audio_transcription.completed` for Quinn's speech and `response.output_audio_transcript.done` for Sloane's speech.
- `app/main.py` — raised log level from WARNING to INFO so application events are visible.

---

### Added
- `app/services/transcripts.py` — `TranscriptCollector` class that captures `conversation.item.created`, `response.function_call_arguments.done`, and `response.audio_transcript.done` events from the OpenAI Realtime WebSocket during a call and writes them as structured JSON to `transcripts/{date}/{call_id}.json` on call end.
- `tests/test_transcripts.py` — 11 unit tests covering event collection, speaker mapping, ordering, and file output structure.

### Changed
- `app/services/relay.py` — `relay()` now accepts an optional `TranscriptCollector` and passes every OpenAI event to it (the collector filters internally).
- `app/api/twilio.py` — `twilio_stream` creates a `TranscriptCollector` and a UUID `call_id` at call start; calls `collector.save(call_id)` in the `finally` block on call end.
