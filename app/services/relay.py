import asyncio
import json
import logging
from typing import Optional

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect
from twilio.rest import Client as TwilioClient
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from app.config import settings
from app.services import tms
from app.services.transcripts import TranscriptCollector

logger = logging.getLogger(__name__)


async def _transfer_call(call_sid: str, to_number: str) -> None:
    client = TwilioClient(settings.twilio_account_sid, settings.twilio_auth_token)
    twiml = f"<Response><Dial>{to_number}</Dial></Response>"
    await asyncio.to_thread(client.calls(call_sid).update, twiml=twiml)


async def relay(twilio_ws: WebSocket, openai_ws: ClientConnection, collector: Optional[TranscriptCollector] = None) -> None:
    """Bridge audio bidirectionally between Twilio Media Streams and OpenAI Realtime."""
    # stream_sid and call_sid arrive in the Twilio "start" event, not at connection time.
    # Shared via nonlocal so openai_to_twilio can include them in outbound events.
    stream_sid: str = ""
    call_sid: str = ""
    # Tracks whether Sloane is actively outputting audio. While True, Quinn's inbound
    # audio is dropped to prevent overlapping speech from polluting Sloane's context.
    sloane_speaking = {"active": False}

    async def twilio_to_openai() -> None:
        nonlocal stream_sid, call_sid
        media_count = 0
        try:
            while True:
                raw = await twilio_ws.receive_text()
                msg = json.loads(raw)
                event = msg.get("event")
                if event == "start":
                    stream_sid = msg["start"]["streamSid"]
                    call_sid = msg["start"].get("callSid", "")
                    logger.info("Twilio stream started sid=%s call_sid=%s", stream_sid, call_sid)
                elif event == "media":
                    media_count += 1
                    if media_count == 1:
                        logger.info("First Twilio media packet received")
                    if not sloane_speaking["active"]:
                        await openai_ws.send(json.dumps({
                            "type": "input_audio_buffer.append",
                            "audio": msg["media"]["payload"],
                        }))
                elif event == "stop":
                    logger.info("Twilio stream stopped after %d media packets", media_count)
                    return
        except WebSocketDisconnect:
            pass

    async def openai_to_twilio() -> None:
        audio_delta_count = 0
        try:
            while True:
                raw = await openai_ws.recv()
                msg = json.loads(raw)
                msg_type = msg.get("type")

                if msg_type == "response.output_audio.delta":
                    audio_delta_count += 1
                    if audio_delta_count == 1:
                        logger.info("First OpenAI audio delta received sid=%s", stream_sid)
                    sloane_speaking["active"] = True
                elif msg_type == "error":
                    logger.error("OpenAI error during call: %s", json.dumps(msg))
                else:
                    logger.info("OpenAI event: %s", msg_type)
                    if msg_type == "response.done" and sloane_speaking["active"]:
                        sloane_speaking["active"] = False
                        await openai_ws.send(json.dumps({"type": "input_audio_buffer.clear"}))

                if collector is not None:
                    collector.add_event(msg)

                if msg_type == "response.output_audio.delta" and stream_sid:
                    await twilio_ws.send_text(json.dumps({
                        "event": "media",
                        "streamSid": stream_sid,
                        "media": {"payload": msg["delta"]},
                    }))
                elif msg_type == "response.function_call_arguments.done":
                    if msg.get("name") == "lookup_pickup":
                        try:
                            args = json.loads(msg["arguments"])
                            pkup_nbr = int(args["pkup_nbr"])
                        except (KeyError, ValueError):
                            logger.exception("Malformed tool call event: %s", msg)
                            continue
                        try:
                            result = await tms.lookup_pickup(pkup_nbr)
                        except Exception:
                            logger.exception("TMS lookup failed for pkup_nbr=%s", pkup_nbr)
                            result = {"error": "Lookup unavailable"}
                        await openai_ws.send(json.dumps({
                            "type": "conversation.item.create",
                            "item": {
                                "type": "function_call_output",
                                "call_id": msg["call_id"],
                                "output": json.dumps(result),
                            },
                        }))
                        await openai_ws.send(json.dumps({"type": "response.create"}))
                    elif msg.get("name") == "transfer_to_agent":
                        logger.info("Transferring call sid=%s to %s", call_sid, settings.transfer_phone_number)
                        # Audio deltas are already queued at Twilio by the time the tool call fires,
                        # but Twilio hasn't finished playing them yet. Wait for playback to drain.
                        await asyncio.sleep(2.5)
                        if call_sid and settings.transfer_phone_number:
                            try:
                                await _transfer_call(call_sid, settings.transfer_phone_number)
                            except Exception:
                                logger.exception("Transfer failed for call_sid=%s", call_sid)
                        await openai_ws.close()
                        return
        except ConnectionClosed:
            pass

    tasks = [
        asyncio.create_task(twilio_to_openai()),
        asyncio.create_task(openai_to_twilio()),
    ]
    try:
        # FIRST_COMPLETED: if either side disconnects, cancel the other so the call exits cleanly.
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
            try:
                await task  # drain CancelledError so it doesn't surface as unhandled
            except asyncio.CancelledError:
                pass
        for task in done:
            if not task.cancelled() and task.exception():
                logger.error("Relay task failed", exc_info=task.exception())
    finally:
        # Twilio WS is managed by FastAPI and closes on its own; OpenAI WS must be closed explicitly.
        try:
            await openai_ws.close()
        except Exception:
            pass
