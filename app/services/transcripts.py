import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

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

    async def save(self, call_id: str) -> None:
        try:
            end_time = datetime.now(timezone.utc)
            # Use start_time for the directory so calls that run past midnight land in the right date folder.
            date_str = self._start_time.strftime("%Y-%m-%d")
            data = {
                "call_id": call_id,
                "start_time": self._start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "duration_seconds": (end_time - self._start_time).total_seconds(),
                "events": self._events,
            }
            if settings.transcript_backend == "blob":
                await self._save_blob(date_str, call_id, data)
            else:
                self._save_local(date_str, call_id, data)
        except Exception as exc:
            logger.warning("Transcript save failed call_id=%s: %s", call_id, exc)

    def _save_local(self, date_str: str, call_id: str, data: dict) -> None:
        path = Path(self._transcript_dir) / date_str / f"{call_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2))
        logger.info("Transcript saved: %s", path)

    async def _save_blob(self, date_str: str, call_id: str, data: dict) -> None:
        from azure.identity.aio import DefaultAzureCredential
        from azure.storage.blob.aio import BlobServiceClient

        account_url = f"https://{settings.transcript_blob_account}.blob.core.windows.net"
        async with DefaultAzureCredential() as credential:
            async with BlobServiceClient(account_url, credential=credential) as client:
                container_client = client.get_container_client(settings.transcript_blob_container)
                blob_name = f"{date_str}/{call_id}.json"
                await container_client.upload_blob(blob_name, json.dumps(data, indent=2))
                logger.info("Transcript saved to blob: %s/%s", settings.transcript_blob_container, blob_name)
