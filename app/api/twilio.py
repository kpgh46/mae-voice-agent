from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter()

TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response><Say>Hello, this is Mae. Please hold while I look up your pickup information.</Say></Response>'


@router.post("/twilio/incoming")
async def incoming_call():
    return Response(content=TWIML, media_type="application/xml")
