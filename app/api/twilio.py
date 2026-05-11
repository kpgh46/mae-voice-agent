import logging

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import Response

from app.services.openai_rt import connect_session
from app.services.relay import relay

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/twilio/incoming")
async def incoming_call(request: Request):
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    scheme = "wss" if forwarded_proto == "https" else "ws"
    host = request.headers.get("host", request.url.netloc)
    stream_url = f"{scheme}://{host}/ws/twilio"
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response><Connect>"
        f'<Stream url="{stream_url}"/>'
        "</Connect></Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket):
    await websocket.accept()
    try:
        openai_ws = await connect_session()
        await relay(websocket, openai_ws)
    except Exception:
        logger.exception("Call failed")
