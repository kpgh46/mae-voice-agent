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

# Fallback cap on waiting for Twilio to confirm the transfer/goodbye script finished
# playing, in case the "mark" echo is ever lost (e.g. call already disconnecting).
TRANSFER_MARK_TIMEOUT_SECONDS = 10.0

# The system prompt requires Sloane to say this exact line before transferring (see
# "Transferring to a Live Agent" in system.py). The model has reliably said this line
# every time a transfer was warranted, even on the occasions it failed to call
# transfer_to_agent afterward — so we watch for the line itself (a plain substring
# match, not a model judgment) and transfer directly the moment it's spoken, instead
# of depending on the tool call.
TRANSFER_LINE_MARKER = "option 3 to reach an agent"

# The system prompt requires Sloane to say this exact closing line on a normal, resolved
# call (see "Step 7 — Closing" in system.py). There's no tool call analogous to
# transfer_to_agent for ending a call happily, and no other signal the call is over —
# Quinn is expected to hang up on hearing this, but if she doesn't, nothing else ends
# the call short of the timeout watchdog transferring it to a live agent, which is the
# wrong outcome for a call that already succeeded. So, same as the transfer line, we
# watch for this exact substring and hang up directly the moment it's spoken.
GOODBYE_LINE_MARKER = "have a great day"

# Calls with Quinn are short and deterministic (bot-to-bot, scripted phrasing). Anything
# still running this long is stuck; force a transfer as a last-resort backstop.
CALL_TIMEOUT_SECONDS = 120.0


async def _transfer_call(call_sid: str, to_number: str) -> None:
    client = TwilioClient(settings.twilio_account_sid, settings.twilio_auth_token)
    twiml = f"<Response><Dial>{to_number}</Dial></Response>"
    await asyncio.to_thread(client.calls(call_sid).update, twiml=twiml)


async def _hangup_call(call_sid: str) -> None:
    # A plain WebSocket close falls through to the <Say>technical difficulty</Say>
    # fallback after <Connect> in twilio.py's TwiML, so ending the call cleanly requires
    # replacing the live call's TwiML via the REST API instead, same as _transfer_call.
    client = TwilioClient(settings.twilio_account_sid, settings.twilio_auth_token)
    twiml = "<Response><Hangup/></Response>"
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
    # Set when Twilio echoes back the "mark" sent after the transfer or goodbye script's
    # audio, confirming Twilio has actually finished playing it (not just that we sent it).
    call_ending_audio_played = asyncio.Event()
    # Guards against ending the call more than once (e.g. the transfer line and a later
    # transfer_to_agent tool call both firing, the timeout watchdog racing either, or the
    # goodbye and transfer lines somehow both matching).
    call_ending = {"active": False}

    async def _begin_transfer() -> None:
        if call_ending["active"]:
            return
        call_ending["active"] = True
        logger.info("Transferring call sid=%s to %s", call_sid, settings.transfer_phone_number)
        # Audio deltas for the transfer script are already queued at Twilio by the time
        # this fires, but Twilio hasn't finished playing them yet. Send a mark after them
        # and wait for Twilio to echo it back, confirming playback actually drained,
        # instead of guessing a fixed delay.
        if stream_sid:
            await twilio_ws.send_text(json.dumps({
                "event": "mark",
                "streamSid": stream_sid,
                "mark": {"name": "transfer"},
            }))
            try:
                await asyncio.wait_for(call_ending_audio_played.wait(), timeout=TRANSFER_MARK_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                logger.warning("Timed out waiting for transfer audio to finish playing call_sid=%s", call_sid)
        if call_sid and settings.transfer_phone_number:
            try:
                await _transfer_call(call_sid, settings.transfer_phone_number)
            except Exception:
                logger.exception("Transfer failed for call_sid=%s", call_sid)
        try:
            await openai_ws.close()
        except Exception:
            pass

    async def _begin_hangup() -> None:
        if call_ending["active"]:
            return
        call_ending["active"] = True
        logger.info("Ending call sid=%s after goodbye", call_sid)
        # Same reasoning as the transfer flow: wait for Twilio to confirm the goodbye
        # audio actually finished playing before hanging up, instead of guessing a delay.
        if stream_sid:
            await twilio_ws.send_text(json.dumps({
                "event": "mark",
                "streamSid": stream_sid,
                "mark": {"name": "goodbye"},
            }))
            try:
                await asyncio.wait_for(call_ending_audio_played.wait(), timeout=TRANSFER_MARK_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                logger.warning("Timed out waiting for goodbye audio to finish playing call_sid=%s", call_sid)
        if call_sid:
            try:
                await _hangup_call(call_sid)
            except Exception:
                logger.exception("Hangup failed for call_sid=%s", call_sid)
        try:
            await openai_ws.close()
        except Exception:
            pass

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
                elif event == "mark":
                    logger.info("Twilio playback mark received: %s", msg.get("mark", {}).get("name"))
                    call_ending_audio_played.set()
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
                elif msg_type == "response.output_audio_transcript.done":
                    transcript_text = (msg.get("transcript") or "").lower()
                    if TRANSFER_LINE_MARKER in transcript_text:
                        await _begin_transfer()
                        return
                    elif GOODBYE_LINE_MARKER in transcript_text:
                        await _begin_hangup()
                        return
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
                        await _begin_transfer()
                        return
        except ConnectionClosed:
            pass

    async def call_timeout_watchdog() -> None:
        await asyncio.sleep(CALL_TIMEOUT_SECONDS)
        logger.warning("Call exceeded %.0fs without ending; forcing transfer call_sid=%s", CALL_TIMEOUT_SECONDS, call_sid)
        await _begin_transfer()

    tasks = [
        asyncio.create_task(twilio_to_openai()),
        asyncio.create_task(openai_to_twilio()),
        asyncio.create_task(call_timeout_watchdog()),
    ]
    try:
        # FIRST_COMPLETED: if any side finishes (disconnect, transfer, or timeout), cancel the rest.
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
