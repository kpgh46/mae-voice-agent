from fastapi import FastAPI
from app.api.twilio import router as twilio_router

app = FastAPI()
app.include_router(twilio_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
