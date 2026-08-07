# Talking to Sloane from your mic (`mic_caller.py`)

A test tool for holding a live voice conversation with Sloane **without Twilio, a phone
number, or the Quinn integration**. You speak into your mic, Sloane answers through your
speakers.

It connects straight to the app's `/ws/twilio` WebSocket and plays the role Twilio
normally plays — sends a `start` event, streams your mic in as G.711 μ-law, and plays
Sloane's audio back. From the app's point of view it is indistinguishable from a real
call, so **nothing in `app/` had to change** and the tool is **backend-agnostic** (it
works against whatever OpenAI/Foundry endpoint the app is configured for).

File: [`tools/test_bot/mic_caller.py`](../tools/test_bot/mic_caller.py)

---

## Prerequisites

```
pip install -r requirements-dev.txt      # adds sounddevice + numpy
```

- **Windows:** nothing else to install — the `sounddevice` wheel bundles PortAudio.
  You **must** enable **Settings → Privacy & security → Microphone → "Let desktop apps
  access your microphone."** If it's off, the mic returns silence with *no error* and
  Sloane simply never responds — it looks like a bug but isn't.
- **macOS:** also run `brew install portaudio` (the system audio library sounddevice
  binds to). Grant mic permission when prompted.

---

## Running it — local app

The app reads config from `.env`, so the cross-platform way to enable mock TMS data is to
put `USE_MOCK_TMS=true` in your `.env`, then:

```
uvicorn app.main:app --port 8000        # terminal 1
python tools/test_bot/mic_caller.py     # terminal 2  (Windows: tools\test_bot\mic_caller.py)
```

> If you'd rather set it inline instead of via `.env`:
> - **PowerShell:** `$env:USE_MOCK_TMS="true"; uvicorn app.main:app --port 8000`
> - **CMD:** `set USE_MOCK_TMS=true && uvicorn app.main:app --port 8000`
> - **bash/zsh:** `USE_MOCK_TMS=true uvicorn app.main:app --port 8000`

Talk, then **pause** — Sloane answers on your pause (OpenAI server-side VAD). You **cannot
interrupt her** mid-sentence; the app drops inbound audio while she's speaking. That's the
real production behavior, not a limitation of the tool. `Ctrl+C` ends the call.

Useful flags: `--list-devices`, `--input-device <index|name>`, `--output-device <index|name>`.

---

## Running it — against the app hosted in Azure

Point `--url` at the Container App and use **`wss://`** (Azure ingress is TLS — plain
`ws://` will not connect):

```
python tools/test_bot/mic_caller.py --url wss://<app>.<region>.azurecontainerapps.io/ws/twilio
```

Requirements on the Azure side:

- **Ingress must be "external"** and not IP-restricted, or your machine can't reach
  `/ws/twilio` at all.
- **First call after idle may lag ~30–60 s or fail — retry.** Scale-to-zero cold start.
  Set min replicas ≥ 1 for the test window to avoid it.

### Which backend the container uses — read before you blame the tool

- **OpenAI-direct works today.** The container needs a valid `OPENAI_API_KEY` and
  `API_PROVIDER=openai`.
- **Foundry is NOT implemented yet.** With `API_PROVIDER=foundry` you'll connect fine over
  `wss://` and then get an **instant silent disconnect** — `connect_session()` raises
  `NotImplementedError` on purpose. This is a **pre-existing app gap, not the mic tool.**
  Implementing it is a focused change in `connect_session()` / `_realtime_url()` in
  [`app/services/openai_rt.py`](../app/services/openai_rt.py); the full checklist (auth
  header / Managed Identity, URL shape, deployment names, session payload, transcript
  event names) is in **Handoff.md §6**. It can only be validated against a live Foundry
  deployment. **Once it's implemented, this tool tests it unchanged.**

---

## Expected quirks (not failures)

| You see… | Why | Action |
|---|---|---|
| A Twilio **404** logged server-side when Sloane transfers or hangs up | The tool uses a fake call SID, so the app's Twilio REST call can't find the call | None — caught, logged, call still ends cleanly. By design. |
| **Can't interrupt Sloane** while she talks | App drops inbound audio while she's speaking (real prod behavior) | Wait for her pause, then talk |
| Minor audio **choppiness** vs. localhost (Azure only) | Internet jitter; the playback buffer pads underruns with silence | None; expected |
| Slightly lo-fi / "phone call" sound | Audio is 8 kHz μ-law telephony — same fidelity as a real call | Expected; this is the wire format |

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Sloane never responds, no errors | Mic access blocked (Windows) or wrong input device | Enable mic privacy setting; try `--list-devices` + `--input-device` |
| Connects then immediately disconnects, no audio | Container is on `API_PROVIDER=foundry` (not implemented), or bad/absent `OPENAI_API_KEY` | Use OpenAI-direct with a valid key; see Handoff.md §6 for Foundry |
| Can't connect at all (Azure) | Used `ws://` instead of `wss://`, or ingress is internal/IP-restricted | Use `wss://`; make ingress external |
| `PortAudioError: Invalid sample rate` | Rare — device rejects even its own reported rate | Try `--input-device` / `--output-device` to pick a different device |

The client opens the mic/speaker at each device's **native** sample rate and resamples
to/from 8 kHz internally, so the common Windows WASAPI "8 kHz not supported" failure does
not apply.

---

## What this tool does NOT replace

Real end-to-end testing — **Quinn (CH Robinson's bot) calling in** — still requires an
actual Twilio number wired to `POST /twilio/incoming`. This tool bypasses that path
entirely; it's for talking to Sloane yourself, not for exercising the Quinn integration.
