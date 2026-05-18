import logging
from fastapi import FastAPI
from app.api.twilio import router as twilio_router

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

app = FastAPI()
app.include_router(twilio_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
