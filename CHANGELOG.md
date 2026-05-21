# Changelog

## Unreleased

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
