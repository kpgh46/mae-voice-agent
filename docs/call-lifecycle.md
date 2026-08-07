# Voice Agent — Inbound Call Lifecycle (End to End)

AI voice agent (Sloane) handling pickup status inquiries from CH Robinson's Quinn.

Components: Twilio · Container Apps · OpenAI Realtime (Azure AI Foundry in prod) · Azure Function · Blob Storage

---

## 01 — Quinn calls the Twilio number

Quinn, CH Robinson's bot, dials the Twilio phone number to check on a pickup. Twilio answers the call on the PSTN side and immediately fires an HTTP webhook to the FastAPI backend: "incoming call from this number." The backend now knows a call has arrived and needs to set up the AI agent to handle it.

```
Quinn dials +1-555-YOUR-NUMBER
Twilio answers
  → POST /twilio/incoming (Twilio signature validated)
  → FastAPI backend
```

**Active components:** Quinn · Twilio · FastAPI backend

---

## 02 — Backend creates the OpenAI Realtime session

The backend opens a WebSocket connection to OpenAI Realtime (Azure AI Foundry in production). This request includes the system prompt — instructions telling the AI agent who it is, what script to follow, and what tools it can invoke. The AI agent is now alive and waiting for audio.

```
FastAPI backend
  → WebSocket connect to OpenAI Realtime
  → Sends: system prompt, voice config, tool definitions
    (lookup_pickup, transfer_to_agent)
  → AI agent session is now active
```

**Active components:** FastAPI backend · OpenAI Realtime

---

## 03 — Backend bridges Twilio audio to OpenAI

The backend responds to Twilio's webhook with TwiML that includes a `<Connect><Stream>` directive. Twilio starts streaming Quinn's audio over a WebSocket to the backend. The backend now holds two open WebSocket connections and relays audio packets between them in real time. Audio is mulaw (pcmu) on both sides, so packets pass through base64-encoded with no transcoding.

```
Twilio → WebSocket (Media Streams) → Backend
Backend → WebSocket → OpenAI Realtime

Audio flows both directions:
  Quinn's voice → Twilio → Backend → OpenAI
  Sloane's voice → Backend → Twilio → Quinn
```

**Active components:** Quinn · Twilio · FastAPI backend · OpenAI Realtime

---

## 04 — Agent asks for the pickup number

The agent follows the script. Sloane greets first (she picks up the call). Quinn opens with her standard greeting about checking on a pickup. Sloane asks for the pickup number. Quinn provides it. OpenAI's speech recognition extracts the number, and the agent triggers a tool call to look it up.

```
Sloane: "Customer Service, this is Pitt Ohio's automated voice
  agent. My name is Sloane, how can I help you?"
Quinn:  "Hey, this is Quinn calling from CH Robinson..."
Sloane: "Can I have the pickup number please?"
Quinn:  "Sure, it's 1-1-5-6-4-6-5"
OpenAI → tool_call: lookup_pickup(1156465)
```

**Active components:** Quinn · Twilio · FastAPI backend · OpenAI Realtime

---

## 05 — Azure Function queries TMS securely

The tool call arrives on the OpenAI WebSocket. The backend receives it, extracts the pickup number, and makes an HTTP GET to the Azure Function. The function sits inside Azure with access to the internal network. It queries the TMS SQL Server (read-only), joins the pkup and pkupship tables, and returns **raw rows** — a two-letter state abbreviation and status codes, with no computed status. The external-facing backend never has a database connection string.

Business logic lives in the app, not the function. Back in `tms.py`, the backend post-processes the raw row: it expands the state name, humanizes dates, and computes a **`branch`** field that drives Sloane's response.

```
OpenAI → tool_call → Backend receives it
Backend → HTTP GET → Azure Function (x-functions-key auth)
Azure Function → SQL query:
  SELECT from pkup JOIN pkupship
  WHERE pkup_nbr = 1156465
Function → raw JSON row → Backend
Backend (tms.py) → compute branch + expand state → tool_result → OpenAI
```

**Branch computation** (in `tms.py`, order matters):

```
pkupship_count > 1        → tms_error   (ambiguous rows; checked first)
COMPLETE + PUSeqStatus 56/89 → NO_FREIGHT
COMPLETE + PUSeqStatus 2/53  → TRANSFER
otherwise                    → PENDING
```

Lookup failures also short-circuit here: a 404 from the function returns `not_found`; any other HTTP/parse failure returns `tms_error`.

**Active components:** FastAPI backend · Azure Function · TMS SQL Server

---

## 06 — Agent delivers the scripted response

OpenAI receives the tool result and Sloane selects the response branch from the `branch` field. There is no on-time vs. rescheduled distinction — the old SCHEDULED/ROLLED split was removed. A pending pickup's date and window are stated plainly, without characterizing them.

```
PENDING → "The pickup is scheduled to be picked up on [ready date]
  between [ready time] and [close time]."
  (State the fact plainly — do NOT say on-time or rescheduled.)

NO_FREIGHT → "The pickup was attempted on [date] at [time]. The
  driver was advised there was no freight" — then:
    · signature present → "by [Signature]."
    · no signature      → "— we do not have additional information noted."
```

After a PENDING or NO_FREIGHT answer, Sloane asks "Is there anything else I can help with?" and fields follow-ups from the same tool data. Generic or why-questions get one fixed answer each, at most once per call.

Some results never produce a status at all — they route straight to a live agent (see Step 06b):

```
TRANSFER branch (PUSeqStatus 2/53) → transfer, no shipper confirmation
tms_error (or any error != not_found) → transfer
not_found → "I wasn't able to locate that pickup number..."
  → one retry → still not found → transfer
```

**Active components:** Quinn · Twilio · FastAPI backend · OpenAI Realtime

---

## 06b — Transfer to a live agent (alternate outcome)

When a transfer condition is met, Sloane says the fixed transfer line and the backend routes the call to the live-agent number. Notably, execution does **not** depend on the model invoking the `transfer_to_agent` tool: `relay.py` watches every transcript for the transfer line (`TRANSFER_LINE_MARKER`, a plain substring of the scripted line — `"option 3 to reach an agent"`) and executes the transfer the instant it hears it. A `call_ending` guard prevents double-ending if the tool call also fires. As a last-resort backstop, a 120s watchdog force-transfers any call that is still running (bot-to-bot calls finish well under a minute).

```
Sloane: "...please select Option 3 to reach an agent who can help."
relay.py hears TRANSFER_LINE_MARKER
  → _transfer_call: replace live call's TwiML via Twilio REST API
  → call redirected to TRANSFER_PHONE_NUMBER
```

Transfer triggers: TRANSFER branch · tms_error · second not-found · shipper wrong after one correction · Quinn presses past both answered follow-up categories.

**Active components:** Quinn · Twilio · FastAPI backend

---

## 07 — Call ends, transcript archived

**Happy path — Sloane hangs up.** There is no `end_call` tool. Sloane delivers her exact closing line and goes silent; `relay.py` watches for it (`GOODBYE_LINE_MARKER`, substring `"have a great day"`) and calls `_begin_hangup()`, which replaces the live call's TwiML with `<Response><Hangup/></Response>` via the Twilio REST API — the same mechanism as a transfer. This is deliberate: the initial TwiML is `<Connect><Stream/></Connect><Say>...technical difficulty...</Say>`, so simply closing the WebSocket would fall through to the `<Say>` and make Quinn hear a technical-difficulty message. The 120s watchdog remains a backstop, but it only knows how to transfer, so the goodbye marker is what ends a *successful* call cleanly.

Throughout the call, the backend collected conversation events — transcriptions, tool calls, timestamps. On teardown it writes a structured JSON transcript to Azure Blob Storage (local filesystem in dev). `save()` is async and awaited during teardown.

```
Sloane: "Thank you for calling Pitt Ohio. Have a great day."
relay.py hears GOODBYE_LINE_MARKER
  → _begin_hangup: replace TwiML with <Hangup/> via Twilio REST API
  → PSTN call ends → both WebSockets close
Backend → assemble transcript
Backend → Azure Blob Storage:
  transcripts/2026-05-05/call-abc123.json
```

> Note: custom App Insights telemetry is **not yet wired up** — emitting a call-outcome metric on teardown is a planned improvement, not current behavior.

**Active components:** FastAPI backend · Twilio (REST) · Blob Storage

---

## Key Takeaways

**Backend is in the audio path.** Every audio packet flows through Container Apps. Two concurrent WebSocket connections per call. Latency matters.

**Secure data access via Azure Function.** The external-facing app never touches the database. An Azure Function acts as a secure gateway, returning only raw rows for the requested pickup; the app computes the status branch.

**Every call ends the same way — by rewriting TwiML.** Both the happy-path hangup and the transfer replace the live call's TwiML via the Twilio REST API, triggered by substring markers in Sloane's speech rather than by the model calling a tool. A 120s watchdog is the last-resort backstop.

**Bot-to-bot conversation.** Quinn's phrasing is consistent and predictable. Edge cases are TMS data issues (not found, ambiguous, transfer-status rows), not unpredictable speech.

**Transcripts enable improvement.** Conversation events are archived as JSON to Blob Storage for review, debugging, and prompt refinement.
