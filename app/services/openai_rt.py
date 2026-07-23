import asyncio
import json
import logging
import websockets
from websockets.asyncio.client import ClientConnection
from app.config import settings
from app.prompts.system import build_system_prompt
from app.prompts.tools import TOOLS

logger = logging.getLogger(__name__)


def _realtime_url() -> str:
    # The base URL is configured as https/http, but Realtime uses WebSockets.
    base = settings.openai_base_url.rstrip("/")
    base = base.replace("https://", "wss://").replace("http://", "ws://")
    return f"{base}/realtime?model={settings.openai_model}"


async def connect_session() -> ClientConnection:
    """Open a Realtime WebSocket, wait for session.created, send session config."""
    if settings.api_provider == "foundry":
        # Everything below this point (URL shape, auth header, and possibly the
        # session.update payload) is written against OpenAI's direct API and has never
        # been run against Foundry. See Handoff.md §6 for the specific gaps to close
        # before this can work — do not attempt to just flip this flag without doing
        # that work first.
        raise NotImplementedError(
            "API_PROVIDER=foundry is not implemented yet. See Handoff.md §6 "
            "('Known production adaptations required') for what connect_session() and "
            "_realtime_url() need before Foundry will work."
        )
    url = _realtime_url()
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
    }
    ws = await websockets.connect(url, additional_headers=headers)
    try:
        # Timeout prevents a hung call if the API never sends session.created.
        msg = await asyncio.wait_for(ws.recv(), timeout=10.0)
    except asyncio.TimeoutError:
        await ws.close()
        raise RuntimeError("Timed out waiting for session.created")
    event = json.loads(msg)
    if event.get("type") != "session.created":
        await ws.close()
        logger.error("OpenAI Realtime error: %s", json.dumps(event))
        err = event.get("error", {})
        detail = err.get("message") or event.get("type")
        raise RuntimeError(f"OpenAI connection failed: {detail}")
    # NOTE: Nested `audio` object is non-standard (OpenAI docs show flat format).
    # The flat format was rejected by the live API; re-validate when migrating to Azure AI Foundry.
    await ws.send(json.dumps({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "output_modalities": ["audio"],
            "instructions": build_system_prompt(),
            "audio": {
                "input": {
                    "format": {"type": "audio/pcmu"},
                    "turn_detection": {"type": "semantic_vad", "eagerness": "high"},
                    "transcription": {"model": settings.whisper_model},
                },
                "output": {
                    "format": {"type": "audio/pcmu"},
                    "voice": settings.agent_voice,
                },
            },
            "tools": TOOLS,
            "tool_choice": "auto",
        },
    }))
    # response.create triggers Sloane's opening greeting immediately after session setup.
    await ws.send(json.dumps({"type": "response.create"}))
    return ws
