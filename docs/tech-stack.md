# Voice Agent — Production Tech Stack (Revised)

> Updated to reflect **inbound call flow**: Quinn (CH Robinson bot) calls in via Twilio, audio relays through the backend to OpenAI Realtime via WebSocket. The backend is in the audio path.

---

## Backend (the core of the system)

| Component | Purpose |
|-----------|---------|
| Python 3.11+ | Runtime |
| FastAPI | HTTP endpoints (Twilio webhooks, API) + WebSocket handling |
| SQLModel | ORM for Azure SQL |
| OpenAI Realtime API (WebSocket) | Server-side connection to the voice model |
| Twilio Media Streams (WebSocket) | Receives audio from inbound calls |
| httpx | Async HTTP client for TMS lookups, token generation |
| python-dotenv | Local environment config (.env) |
| uvicorn | ASGI server |

**What changed:** The backend now manages two concurrent WebSocket connections per call — one to Twilio (inbound audio) and one to OpenAI Realtime (AI processing). It relays audio packets between them. All conversation logic, tool definitions, and the system prompt live here. The `@openai/agents` SDK (TypeScript) is replaced by direct use of the OpenAI Realtime WebSocket API from Python.

---

## Frontend (deferred / optional)

| Component | Purpose |
|-----------|---------|
| TypeScript, Vite | Build tooling if/when a dashboard is needed |
| Vanilla TS | Monitoring dashboard — active calls, outcomes, pickup status |

**What changed:** The frontend is no longer in the audio path. No WebRTC, no `@openai/agents` SDK, no direct OpenAI connection. It becomes a monitoring/admin dashboard and is not required for the voice agent to function. Can be built later.

---

## AI / Voice

| Component | Purpose |
|-----------|---------|
| OpenAI Realtime API via WebSocket | Voice model for the conversation (server-side) |
| Model: gpt-realtime-mini (dev) / gpt-realtime (prod) | Speech-to-speech conversation |

**What changed:** Connection method is now WebSocket (server-to-server) instead of WebRTC (browser-to-server). The model and capabilities are the same.

---

## Azure Services

| Service | Purpose | Priority |
|---------|---------|----------|
| Azure Container Apps | Runs FastAPI server. Must support long-lived WebSocket connections for the duration of each call. | Required — Day 1 |
| Azure SQL Database | Stores pickup call logs, outcomes, and any appointment data. | Required — Day 1 |
| Azure Key Vault | Stores OpenAI API keys, Twilio credentials, TMS credentials. Retrieved at runtime via Managed Identity. | Required — Day 1 |
| Azure AI Foundry (OpenAI) | Hosts the GPT Realtime model in production. Backend connects via WebSocket using ephemeral tokens. | Required — Day 1 |
| Microsoft Entra ID | Managed Identity authentication between Azure services. SSO for dashboard access (if built). | Required — Day 1 |
| Azure Monitor + App Insights | Logs, exceptions, call metrics, performance. Critical for a system where you can't "see" what's happening on calls. | Required — Day 1 |
| Azure Static Web Apps | Serves the monitoring dashboard frontend. Proxies /api to Container Apps. | Deferred — not needed until dashboard is built |
| Azure Front Door | TLS, CDN, WAF. | Deferred — evaluate after initial deployment |

**What changed:** Static Web Apps drops to deferred. Container Apps becomes more critical since it's in the audio path. App Insights becomes even more important — without a browser UI, monitoring is your only visibility into live calls.

---

## External / Supporting Services

| Service | Purpose | Notes |
|---------|---------|-------|
| Twilio | Receives inbound PSTN calls from Quinn. Streams audio to backend via Media Streams WebSocket. | Inbound number needed. Configure TwiML webhook to point at Container Apps. |
| Twilio Phone Number | The number Quinn dials to reach your agent. | Must be provisioned and configured for inbound. |
| PITT OHIO TMS | System of record for pickup data — pickup numbers, shipper/consignee details, pickup windows, driver status. | Integration complexity depends on available APIs. Mock this during development. |

**What changed:** Twilio is now configured for inbound calls instead of outbound. The webhook fires when Quinn calls in, rather than the backend initiating calls.

---

## Key Architecture Notes

- **Backend is in the audio path.** Every audio packet flows through Container Apps. Latency and reliability of the WebSocket relay directly affect call quality.
- **Two WebSockets per call.** Each active call holds one Twilio Media Streams WebSocket and one OpenAI Realtime WebSocket. Container Apps must be configured for this (idle timeouts, connection limits, scaling).
- **No browser required for the agent to function.** The voice agent works entirely server-side. A browser dashboard is a nice-to-have for monitoring.
- **Bot-to-bot conversation.** Quinn's phrasing is consistent and predictable, which simplifies the system prompt and reduces edge cases compared to human callers.
