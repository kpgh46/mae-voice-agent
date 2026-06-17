import logging
from uuid import uuid4

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import Response

from app.config import settings
from app.services.openai_rt import connect_session
from app.services.relay import relay
from app.services.transcripts import TranscriptCollector

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/twilio/incoming")
async def incoming_call(request: Request):
    # Use x-forwarded-proto rather than request.url.scheme: the app runs behind a proxy,
    # so request.url.scheme is always "http" even in production where Twilio requires wss://.
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    scheme = "wss" if forwarded_proto == "https" else "ws"
    host = request.headers.get("host", request.url.netloc)
    stream_url = f"{scheme}://{host}/ws/twilio"
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Start><Recording/></Start>"
        "<Connect>"
        f'<Stream url="{stream_url}"/>'
        "</Connect>"
        "<Say>We're sorry, we experienced a technical difficulty. Please try your call again.</Say>"
        "</Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket):
    await websocket.accept()
    call_id = str(uuid4())
    collector = TranscriptCollector(transcript_dir=settings.transcript_dir)
    try:
        openai_ws = await connect_session()
        await relay(websocket, openai_ws, collector)
    except Exception:
        logger.exception("Call failed call_id=%s", call_id)
    finally:
        # Save transcript in finally so the call record is preserved even when relay raises.
        try:
            collector.save(call_id)
        except Exception:
            logger.exception("Failed to save transcript call_id=%s", call_id)
