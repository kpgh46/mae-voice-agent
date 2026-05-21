import logging
from fastapi import FastAPI
from app.api.twilio import router as twilio_router

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
# websockets logs every frame at INFO during audio streaming, which drowns out app logs.
logging.getLogger("websockets").setLevel(logging.WARNING)

app = FastAPI()
app.include_router(twilio_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
