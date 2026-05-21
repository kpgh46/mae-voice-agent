# Sloane Voice Agent

Inbound voice agent that answers calls from Quinn (CH Robinson's bot) and provides pickup status updates via Twilio and OpenAI Realtime.

## Setup

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env   # fill in credentials

```

## Run

```bash
uvicorn app.main:app --reload
mae-voice-agent % cloudflared tunnel --url http://localhost:8000
```

## Test

```bash
pytest
```

##

Setup Note 5/11: set env variables.
Run cloudflared tunnel --url http://localhost:8000 from project root in terminal
uvicorn app.main:app --reload from project root
call 19015894446 from cell phone.
