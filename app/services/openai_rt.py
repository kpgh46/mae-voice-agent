import asyncio
import json
import websockets
from websockets.asyncio.client import ClientConnection
from app.config import settings
from app.prompts.system import SYSTEM_PROMPT
from app.prompts.tools import TOOLS


def _realtime_url() -> str:
    base = settings.openai_base_url.rstrip("/")
    base = base.replace("https://", "wss://").replace("http://", "ws://")
    return f"{base}/realtime?model={settings.openai_model}"


async def connect_session() -> ClientConnection:
    """Open a Realtime WebSocket, wait for session.created, send session config."""
    url = _realtime_url()
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "OpenAI-Beta": "realtime=v1",
    }
    ws = await websockets.connect(url, additional_headers=headers)
    try:
        msg = await asyncio.wait_for(ws.recv(), timeout=10.0)
    except asyncio.TimeoutError:
        await ws.close()
        raise RuntimeError("Timed out waiting for session.created")
    event = json.loads(msg)
    if event.get("type") != "session.created":
        await ws.close()
        raise RuntimeError(f"Unexpected first event: {event.get('type')!r}")
    await ws.send(json.dumps({
        "type": "session.update",
        "session": {
            "modalities": ["text", "audio"],
            "instructions": SYSTEM_PROMPT,
            "voice": settings.agent_voice,
            "input_audio_format": "g711_ulaw",
            "output_audio_format": "g711_ulaw",
            "turn_detection": {"type": "server_vad"},
            "tools": TOOLS,
            "tool_choice": "auto",
        },
    }))
    return ws
