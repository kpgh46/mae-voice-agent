# Changelog

## Unreleased

### Added
- `tools/test_bot/` — Quinn test bot that simulates an inbound call from CH Robinson's bot for automated end-to-end testing. Places an outbound Twilio call to Sloane's number, runs an OpenAI Realtime session as Quinn following a scenario script, relays audio via Twilio, and saves a transcript to `tools/test_bot/results/`. Run with `python tools/test_bot/caller.py --scenario <name>` from the project root. Requires `TEST_BOT_TWILIO_NUMBER` and `TEST_BOT_HOST` in `.env`; for local dev run `cloudflared tunnel --url http://localhost:8001` to get a public URL for `TEST_BOT_HOST`. `twilio` added to `requirements-dev.txt`.
- `tools/test_bot/scenarios/` — Six scenario scripts: `happy_path_rolled`, `happy_path_no_freight`, `happy_path_scheduled`, `pickup_not_found`, `wrong_shipper`, `off_script`.

### Changed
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
