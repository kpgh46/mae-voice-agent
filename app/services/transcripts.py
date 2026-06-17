import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

# Only these three event types carry human-readable content; everything else (audio deltas,
# session state updates, etc.) is discarded to keep transcripts readable and small.
_TRACKED_EVENTS = frozenset({
    "conversation.item.input_audio_transcription.completed",  # Quinn's speech
    "response.function_call_arguments.done",                  # TMS lookup calls (Sloane action)
    "response.output_audio_transcript.done",                  # Sloane's speech
})


class TranscriptCollector:
    def __init__(self, transcript_dir: str = "transcripts"):
        self._transcript_dir = transcript_dir
        self._start_time = datetime.now(timezone.utc)
        self._events: list[dict] = []

    def add_event(self, event: dict) -> None:
        msg_type = event.get("type")
        if msg_type not in _TRACKED_EVENTS:
            return

        timestamp = datetime.now(timezone.utc).isoformat()

        if msg_type == "conversation.item.input_audio_transcription.completed":
            self._events.append({
                "timestamp": timestamp,
                "speaker": "quinn",
                "type": msg_type,
                "content": event.get("transcript", ""),
            })

        elif msg_type == "response.function_call_arguments.done":
            self._events.append({
                "timestamp": timestamp,
                "speaker": "sloane",
                "type": msg_type,
                "content": {"function": event.get("name"), "arguments": event.get("arguments")},
            })

        elif msg_type == "response.output_audio_transcript.done":
            self._events.append({
                "timestamp": timestamp,
                "speaker": "sloane",
                "type": msg_type,
                "content": event.get("transcript", ""),
            })

    def save(self, call_id: str) -> None:
        try:
            end_time = datetime.now(timezone.utc)
            # Use start_time for the directory so calls that run past midnight land in the right date folder.
            date_str = self._start_time.strftime("%Y-%m-%d")
            path = Path(self._transcript_dir) / date_str / f"{call_id}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "call_id": call_id,
                "start_time": self._start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "duration_seconds": (end_time - self._start_time).total_seconds(),
                "events": self._events,
            }
            path.write_text(json.dumps(data, indent=2))
            logger.info("Transcript saved: %s", path)
        except Exception as exc:
            logger.warning("Transcript save failed call_id=%s: %s", call_id, exc)
