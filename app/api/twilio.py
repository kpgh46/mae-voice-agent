import logging
from uuid import uuid4

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import JSONResponse, Response
from twilio.request_validator import RequestValidator

from app.config import settings
from app.services.openai_rt import connect_session
from app.services.relay import relay
from app.services.transcripts import TranscriptCollector

router = APIRouter()
logger = logging.getLogger(__name__)

_validator = RequestValidator(settings.twilio_auth_token)


@router.post("/twilio/incoming")
async def incoming_call(request: Request):
    if settings.validate_twilio_signature:
        form_data = await request.form()
        params = dict(form_data)
        host = request.headers.get("x-forwarded-host") or request.headers.get("host", request.url.netloc)
        url = f"https://{host}/twilio/incoming"
        signature = request.headers.get("x-twilio-signature", "")
        if not _validator.validate(url, params, signature):
            logger.warning("Twilio signature validation failed url=%s", url)
            return JSONResponse(status_code=403, content={"detail": "Invalid Twilio signature"})
    else:
        logger.warning("Twilio signature validation is disabled")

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
