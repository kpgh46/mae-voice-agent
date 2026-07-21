# Changelog

## Unreleased

### Changed
- `app/prompts/system.py` — consolidated the scripted outcomes to reduce prompt size and make behavior more predictable. App logic (`tms.py`) untouched; script-only change.
  - **Transfer**: five per-situation triggers (`branch == "TRANSFER"`, `error == "tms_error"`, second not-found, wrong-shipper-twice, follow-up exhaustion) now share one response block instead of scattered wording. No triggers were dropped — the wrong-shipper condition is retained as the fifth condition in the unified list.
  - **Not-found flow**: the "I wasn't able to locate that pickup number" line moved to "Tool Usage" and is now explicitly scoped to `error == "not_found"` only, so it no longer overlaps with the immediate-transfer `tms_error`/`TRANSFER` paths. Second not-found has no wording of its own — it's just a transfer trigger.
  - **PENDING follow-ups rewritten from a press-count ladder to a question-conditional model.** Previously: 1st press always got "driver was unable to arrive" regardless of what was asked, 2nd got "no additional information," 3rd transferred — meaning a *general* "anything else?" could get the *specific* driver-unable line, which doesn't answer it. Now: Quinn's question is classified into GENERAL ("no additional information") or SPECIFIC WHY ("driver was unable to arrive by the close time"), each answerable once regardless of order asked; unclassifiable questions default to GENERAL. Transfers when Quinn presses after both have been answered, or repeats a category she's already gotten an answer for.
  - **NO_FREIGHT's two wording variants (signature / no signature) merged into one template** with a conditional closing clause — same two spoken outcomes, one script block instead of two.
  - **Step 4 (confirm the shipper) now skips entirely for TRANSFER/`tms_error` results.** Previously Step 4 always confirmed the shipper before Step 5 branched on `branch`, so a TRANSFER-branch pickup would still get "I have a pickup for [shipper] in [city], [state]. Is that correct?" before transferring — contradicting Step 5's own "do not describe the pickup at all" instruction for that branch. Step 4 now checks `branch`/`error` first and routes straight to the transfer flow for TRANSFER or `tms_error`, confirming only for PENDING/NO_FREIGHT results. The now-unreachable `branch = "TRANSFER"` block was removed from Step 5.
- Full test suite re-run after this change: 53/53 pass, unaffected — no test in `tests/` asserts against `system.py`'s prompt text, so this is a behavior-only change not covered by automated tests. Verify live via a call exercising the wrong-shipper, not-found-twice, TRANSFER-branch (no confirmation), and both follow-up categories.

**Documented, not yet fixed:** the SPECIFIC WHY line ("our driver was unable to arrive by the close time") is not verified against TMS data — nothing in the tool result confirms a missed attempt without `PUSeqStatus` code 63 (rescheduled), which is currently unhandled (falls through to `PENDING`, per the earlier branch redesign). Scoping this line to only fire on a direct why-question (rather than firing unconditionally on any follow-up, as before) reduces how often an unverified claim is spoken, but doesn't eliminate it. Wiring code 63 in as the actual precondition for this line is a documented future refinement, not done here.

### Changed
- Pickup status branches redesigned per customer service business rules. `app/services/tms.py`'s `_compute_branch` no longer compares `pkup_ready_dte` to today's date; `SCHEDULED` and `ROLLED` are merged into a single `PENDING` branch (Sloane states the ready date/window plainly without characterizing it as on-time or rescheduled). `NO_FREIGHT` now matches `PUSeqStatus` 89 or 56 (previously 89 only). New `TRANSFER` branch matches `PUSeqStatus` 2 or 53 on a `COMPLETE` pickup and routes straight to a live agent without describing the pickup. New ambiguity check: if the TMS response's `pkupship_count` is greater than 1, `_postprocess` returns the existing `tms_error` shape before any branch is computed — the flat record's `PUSeqStatus`/`signature` can't be trusted as coming from the right row, so this check runs first, ahead of every other check. `_mock_pickups()` updated to include `pkupship_count` on every record and added pickups 1005/1006 (TRANSFER, codes 2/53) and 1007 (ambiguous, `pkupship_count: 2`, also carries `PUSeqStatus: 89` to regression-test that ambiguity wins over NO_FREIGHT).
- `app/prompts/system.py` — Step 5 rewritten for the new branches: `PENDING` states the date/window without an on-time/rescheduled characterization; `TRANSFER` skips straight to the transfer flow with no description of the pickup. Step 6 follow-ups now escalate through two fixed lines ("driver was unable to arrive by the close time", then "we do not have any additional information") before transferring on a third press. Transfer trigger list now includes `branch == "TRANSFER"` alongside the existing `error`-key and conversational triggers. Transfer line changed from "Let me connect you with one of our agents who can help" to instruct the caller to select Option 3 from the main menu.
- `app/prompts/tools.py` — `lookup_pickup` tool description updated to list `PENDING`, `NO_FREIGHT`, `TRANSFER` instead of the old `SCHEDULED`, `ROLLED`, `NO_FREIGHT`.
- `tests/test_tms.py` — rewritten for the new branch set: `PENDING` (today and future date), `NO_FREIGHT` (codes 89 and 56), `TRANSFER` (codes 2 and 53), ambiguous `pkupship_count` in both mock and HTTP mode (including the tie-break case where an ambiguous count wins over a matching NO_FREIGHT code). Old `SCHEDULED`/`ROLLED` tests removed.

- `tools/eval/expected.py` — updated for the new branch set. `happy_path_rolled`/`happy_path_scheduled` scenarios removed (both collapsed to `PENDING`); replaced with `pending_pickup` (pickup 1002). Added `transfer_complete` (pickup 1005, `TRANSFER` branch) and `ambiguous_pickup` (pickup 1007, `pkupship_count: 2` → `tms_error`, using the eval-only pseudo-branch label `TMS_ERROR` alongside the existing `NOT_FOUND` pseudo-label). `happy_path_no_freight`, `pickup_not_found`, `wrong_shipper`, `off_script` kept, with `wrong_shipper`/`off_script`'s `branch` field relabeled `PENDING`.
- `tools/eval/evaluate.py` — `_check_branch_rolled`/`_check_branch_scheduled` merged into `_check_branch_pending` (checks for "scheduled to be picked up"). New `_check_no_pickup_description` verifies Sloane didn't describe the pickup before transferring (used for both `TRANSFER` and `TMS_ERROR`). `_check_no_wrong_branch`'s phrase map updated for the two real describable branches (`PENDING`, `NO_FREIGHT`); the obsolete "on board" phrase (old `SCHEDULED` wording, no longer spoken) removed. DATA-section skip condition extended to also skip `TMS_ERROR` (no shipper data is ever returned for an ambiguous lookup). BUSINESS-section branch dispatch adds a shared `TRANSFER`/`TMS_ERROR` case (transfer preamble + tool call + no pickup description) ahead of the PENDING/NO_FREIGHT status-language case. Also fixed `_TRANSFER_PHRASES` (`["main menu", "option 3", "reach an agent"]`), which still referenced the pre-redesign transfer line ("connect you", "one of our agents") and would have failed to detect the current transfer wording in every transfer-related check.
- `tools/test_bot/scenarios/` — removed `happy_path_rolled.txt` and `happy_path_scheduled.txt` (both exercised the same pickup-status data now merged into one `PENDING` outcome); added `pending_pickup.txt` (pickup 1002), `transfer_complete.txt` (pickup 1005, TRANSFER via PUSeqStatus 2), and `ambiguous_pickup.txt` (pickup 1007, ambiguous `pkupship_count`).
- `tools/eval/run_suite.py` — its own hardcoded `_SCENARIOS` list still had `happy_path_rolled`/`happy_path_scheduled`, out of sync with `expected.py`; updated to `pending_pickup`/`transfer_complete`/`ambiguous_pickup` (now matches `EXPECTED.keys()` exactly). Also corrected stale `happy_path_rolled` usage examples in `evaluate.py` and `caller.py` docstrings to `pending_pickup`.

**Not yet updated (flagged, not fixed in this change):** result files in `tools/test_bot/results/` from before this redesign (scenario names `happy_path_rolled`/`happy_path_scheduled`, old transfer wording) are historical artifacts and will no longer evaluate under the current `EXPECTED` dict — re-run the test bot to get current results. The eval/test-bot changes above are tooling only; `app/` was not touched in this pass, and neither was the Azure Function repo (`sloane-tms-function`).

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
