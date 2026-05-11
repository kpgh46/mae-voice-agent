# Mae Voice Agent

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
```

## Test

```bash
pytest
```
