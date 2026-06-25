#!/usr/bin/env python3
"""Quinn test bot — places an outbound call to Sloane and follows a scenario script.

Usage (from project root):
    python tools/test_bot/caller.py --scenario happy_path_rolled

Requires TEST_BOT_TWILIO_NUMBER and TEST_BOT_HOST in .env (or env vars).
TEST_BOT_HOST must be publicly reachable by Twilio. For local dev:
    cloudflared tunnel --url http://localhost:8001
Set TEST_BOT_HOST to the hostname printed by that command (e.g. abc123.trycloudflare.com).
"""

import argparse
import asyncio
import base64
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import uvicorn
import websockets
from fastapi import FastAPI, WebSocket
from starlette.websockets import WebSocketDisconnect
from twilio.rest import Client as TwilioClient
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.config import settings as app_settings
from tools.test_bot.config import bot_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
RESULTS_DIR = Path(__file__).parent / "results"

_TRANSCRIPT_EVENTS = frozenset({
    "conversation.item.input_audio_transcription.completed",
    "response.output_audio_transcript.done",
})


def load_scenario(name: str) -> str:
    path = SCENARIOS_DIR / f"{name}.txt"
    if not path.exists():
        available = [p.stem for p in SCENARIOS_DIR.glob("*.txt")]
        raise FileNotFoundError(
            f"Scenario '{name}' not found. Available: {', '.join(sorted(available))}"
        )
    return path.read_text().strip()


def _is_mulaw_silence(audio_b64: str, threshold: float = 0.85) -> bool:
    """Returns True if the audio chunk is effectively silent.

    In transmitted G.711 μ-law, bits 6-4 of each byte represent the amplitude segment
    (inverted from the pre-XOR value). When all three bits are set (mask 0x70 == 0x70),
    the byte is in segment 0 — the quietest range. Silence packets are filled with these.
    """
    data = base64.b64decode(audio_b64)
    if not data:
        return True
    quiet = sum(1 for b in data if (b & 0x70) == 0x70)
    return quiet / len(data) >= threshold


def _realtime_url() -> str:
    base = app_settings.openai_base_url.rstrip("/")
    base = base.replace("https://", "wss://").replace("http://", "ws://")
    return f"{base}/realtime?model={app_settings.openai_model}"


async def connect_quinn_session(prompt: str) -> ClientConnection:
    """Open an OpenAI Realtime session configured with Quinn's scenario prompt."""
    url = _realtime_url()
    logger.info("connect_quinn_session: connecting to %s", url)
    headers = {"Authorization": f"Bearer {app_settings.openai_api_key}"}
    ws = await websockets.connect(url, additional_headers=headers)
    logger.info("connect_quinn_session: WebSocket open, waiting for session.created")
    try:
        msg = await asyncio.wait_for(ws.recv(), timeout=10.0)
    except asyncio.TimeoutError:
        await ws.close()
        raise RuntimeError("Timed out waiting for session.created from OpenAI")
    event = json.loads(msg)
    logger.info("connect_quinn_session: received %s", event.get("type"))
    if event.get("type") != "session.created":
        await ws.close()
        raise RuntimeError(f"Unexpected first event from OpenAI: {event.get('type')!r}")
    # Same nested audio format used by the main app (flat format is rejected by the live API).
    logger.info("connect_quinn_session: sending session.update")
    await ws.send(json.dumps({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "output_modalities": ["audio"],
            "instructions": prompt,
            "audio": {
                "input": {
                    "format": {"type": "audio/pcmu"},
                    "transcription": {"model": app_settings.whisper_model},
                },
                "output": {
                    "format": {"type": "audio/pcmu"},
                    # Different voice so Quinn sounds distinct from Sloane in recordings.
                    "voice": "coral",
                },
            },
            "tools": [],
            "tool_choice": "none",
        },
    }))
    # Do NOT fire response.create here — Sloane answers first. Turn detection is handled
    # by silence_watcher in relay_quinn (the API rejects turn_detection in all positions).
    logger.info("connect_quinn_session: session.update sent, session ready")
    return ws


async def relay_quinn(twilio_ws: WebSocket, openai_ws: ClientConnection, events: list) -> None:
    """Bridge audio bidirectionally between Twilio and Quinn's OpenAI session."""
    stream_sid: str = ""
    state = {"last_outbound_at": 0.0, "outbound_rcvd": False, "quinn_responding": False}

    async def twilio_to_openai() -> None:
        nonlocal stream_sid
        inbound_count = 0
        outbound_count = 0
        logger.info("twilio_to_openai: task started")
        try:
            while True:
                raw = await twilio_ws.receive_text()
                msg = json.loads(raw)
                event = msg.get("event")
                if event == "start":
                    stream_sid = msg["start"]["streamSid"]
                    logger.info("Quinn Twilio stream started sid=%s tracks=%s", stream_sid, msg["start"].get("tracks"))
                elif event == "media":
                    track = msg["media"].get("track", "unknown")
                    if track == "inbound":
                        inbound_count += 1
                    else:
                        outbound_count += 1
                    if not _is_mulaw_silence(msg["media"]["payload"]):
                        state["last_outbound_at"] = asyncio.get_running_loop().time()
                        state["outbound_rcvd"] = True
                    if inbound_count + outbound_count <= 5:
                        logger.info("Media event track=%s (inbound=%d outbound=%d so far)", track, inbound_count, outbound_count)
                    await openai_ws.send(json.dumps({
                        "type": "input_audio_buffer.append",
                        "audio": msg["media"]["payload"],
                    }))
                elif event == "stop":
                    logger.info("Quinn Twilio stream stopped (inbound=%d outbound=%d)", inbound_count, outbound_count)
                    return
                else:
                    logger.info("twilio_to_openai: unexpected Twilio event=%r", event)
        except WebSocketDisconnect:
            logger.info("twilio_to_openai: WebSocketDisconnect")
        except Exception as exc:
            logger.exception("twilio_to_openai: unexpected exception — %s: %s", type(exc).__name__, exc)
        logger.info("twilio_to_openai: task exiting")

    async def openai_to_twilio() -> None:
        logger.info("openai_to_twilio: task started")
        try:
            while True:
                raw = await openai_ws.recv()
                msg = json.loads(raw)
                msg_type = msg.get("type")
                if msg_type != "response.output_audio.delta":
                    logger.info("OpenAI event: %s", msg_type)
                if msg_type == "error":
                    logger.error("OpenAI error: %s", json.dumps(msg))
                if msg_type == "response.created":
                    state["quinn_responding"] = True
                    state["outbound_rcvd"] = False
                if msg_type == "response.done":
                    state["quinn_responding"] = False
                if msg_type in _TRANSCRIPT_EVENTS:
                    speaker = "sloane" if "input_audio" in msg_type else "quinn"
                    content = msg.get("transcript", "")
                    events.append({
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "type": msg_type,
                        # input_audio_transcription = Sloane speaking (Quinn heard it)
                        # output_audio_transcript = Quinn speaking
                        "speaker": speaker,
                        "content": content,
                    })
                    content_lower = content.lower()
                    if (speaker == "sloane"
                            and ("goodbye" in content_lower or "have a great day" in content_lower)):
                        logger.info("Sloane said goodbye, closing relay in 5 seconds")
                        await asyncio.sleep(5)
                        return
                if msg_type == "response.output_audio.delta" and stream_sid:
                    await twilio_ws.send_text(json.dumps({
                        "event": "media",
                        "streamSid": stream_sid,
                        "media": {"payload": msg["delta"]},
                    }))
        except ConnectionClosed as exc:
            logger.info("openai_to_twilio: ConnectionClosed — code=%s reason=%r", exc.rcvd and exc.rcvd.code, exc.rcvd and exc.rcvd.reason)
        except Exception as exc:
            logger.exception("openai_to_twilio: unexpected exception — %s: %s", type(exc).__name__, exc)
        logger.info("openai_to_twilio: task exiting")

    async def silence_watcher() -> None:
        logger.info("silence_watcher: task started")
        try:
            while True:
                await asyncio.sleep(0.25)
                if (state["outbound_rcvd"]
                        and not state["quinn_responding"]
                        and asyncio.get_running_loop().time() - state["last_outbound_at"] >= 1.5):
                    elapsed = asyncio.get_running_loop().time() - state["last_outbound_at"]
                    state["outbound_rcvd"] = False
                    logger.info("Quinn: %.2fs of post-speech silence, committing buffer and creating response", elapsed)
                    await openai_ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
                    await openai_ws.send(json.dumps({"type": "response.create"}))
        except Exception as exc:
            logger.exception("silence_watcher: unexpected exception — %s: %s", type(exc).__name__, exc)
        logger.info("silence_watcher: task exiting")

    tasks = [
        asyncio.create_task(twilio_to_openai()),
        asyncio.create_task(openai_to_twilio()),
        asyncio.create_task(silence_watcher()),
    ]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    try:
        await openai_ws.close()
    except Exception:
        pass


def build_app(scenario_prompt: str, call_result: dict) -> FastAPI:
    app = FastAPI()

    @app.websocket("/ws/quinn")
    async def quinn_stream(websocket: WebSocket):
        logger.info("quinn_stream: Twilio connected from %s", websocket.client)
        await websocket.accept()
        logger.info("quinn_stream: WebSocket accepted")
        events: list = []
        start = datetime.now(timezone.utc)
        try:
            logger.info("quinn_stream: calling connect_quinn_session")
            openai_ws = await connect_quinn_session(scenario_prompt)
            logger.info("quinn_stream: OpenAI session ready, entering relay")
            await relay_quinn(websocket, openai_ws, events)
            logger.info("quinn_stream: relay returned normally")
        except Exception as exc:
            logger.exception("quinn_stream: unhandled exception — %s: %s", type(exc).__name__, exc)
        finally:
            end = datetime.now(timezone.utc)
            call_result["duration_seconds"] = (end - start).total_seconds()
            call_result["events"] = events
            call_result["completed"] = True
            logger.info("quinn_stream: handler exiting (duration=%.1fs, events=%d)",
                        call_result["duration_seconds"], len(call_result["events"]))

    return app


async def run(scenario: str) -> None:
    if not bot_settings.test_bot_twilio_number:
        raise RuntimeError("TEST_BOT_TWILIO_NUMBER is not set")
    if not bot_settings.test_bot_host:
        raise RuntimeError(
            "TEST_BOT_HOST is not set. Run 'cloudflared tunnel --url http://localhost:8001' "
            "and set TEST_BOT_HOST to the hostname it prints (e.g. abc123.trycloudflare.com)."
        )

    scenario_prompt = load_scenario(scenario)
    call_result: dict = {"completed": False, "duration_seconds": 0.0, "events": []}

    app = build_app(scenario_prompt, call_result)
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=bot_settings.test_bot_port, log_level="info"))
    server_task = asyncio.create_task(server.serve())

    while not server.started:
        await asyncio.sleep(0.1)
    logger.info("Test bot server listening on port %d", bot_settings.test_bot_port)

    host = bot_settings.test_bot_host.removeprefix("https://").removeprefix("http://").rstrip("/")
    stream_url = f"wss://{host}/ws/quinn"
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Connect><Stream url="{stream_url}"/></Connect></Response>'
    )
    twilio_client = TwilioClient(app_settings.twilio_account_sid, app_settings.twilio_auth_token)
    call = twilio_client.calls.create(
        twiml=twiml,
        to=app_settings.twilio_phone_number,
        from_=bot_settings.test_bot_twilio_number,
    )
    call_start = datetime.now(timezone.utc)
    logger.info("Call placed: SID=%s status=%s", call.sid, call.status)

    # Wait for the WebSocket session to complete (max 120 seconds).
    for _ in range(120):
        if call_result["completed"]:
            break
        await asyncio.sleep(1.0)

    server.should_exit = True
    await server_task

    RESULTS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    result_path = RESULTS_DIR / f"{scenario}_{timestamp}.json"
    result_path.write_text(json.dumps({
        "scenario": scenario,
        "call_sid": call.sid,
        "start_time": call_start.isoformat(),
        "duration_seconds": call_result["duration_seconds"],
        "completed": call_result["completed"],
        "events": call_result["events"],
    }, indent=2))

    status = "completed" if call_result["completed"] else "timed out"
    print(f"\n--- Test Bot Summary ---")
    print(f"Scenario:  {scenario}")
    print(f"Duration:  {call_result['duration_seconds']:.1f}s")
    print(f"Status:    {status}")
    print(f"Result:    {result_path}")
    print(f"Call SID:  {call.sid}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Quinn test bot — simulates Quinn calling Sloane")
    parser.add_argument("--scenario", required=True, help="Scenario name (e.g. happy_path_rolled)")
    args = parser.parse_args()
    asyncio.run(run(args.scenario))


if __name__ == "__main__":
    main()
