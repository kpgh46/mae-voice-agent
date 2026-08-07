#!/usr/bin/env python3
"""Talk to Sloane from your own microphone — no Twilio, no phone number.

This connects to the app's Twilio Media Streams WebSocket (/ws/twilio) directly and
plays the role Twilio normally plays: it sends a "start" event, then streams your mic
audio in as G.711 mu-law (pcmu) "media" frames, and plays Sloane's audio back through
your speakers. From the app's point of view it is indistinguishable from a real call,
so nothing in app/ changes.

Usage (from project root):
    # 1. Start the app in one terminal:
    USE_MOCK_TMS=true uvicorn app.main:app --port 8000
    # 2. Talk to Sloane in another:
    python tools/test_bot/mic_caller.py

Prerequisites:
    pip install -r requirements-dev.txt   # adds sounddevice + numpy
    # macOS also needs the PortAudio system lib: `brew install portaudio`.
    # Windows: nothing extra — the sounddevice wheel bundles PortAudio. Enable
    # Settings > Privacy > Microphone > "Let desktop apps access your microphone",
    # or the mic returns silence with no error and Sloane never responds.

Notes:
  - Turn-taking is handled by OpenAI's server-side semantic VAD (see openai_rt.py) —
    just talk and pause; Sloane answers when you stop. No push-to-talk needed.
  - Transfer and hangup: when Sloane speaks the transfer or goodbye line, the app calls
    the Twilio REST API with this call's SID to redirect/hang up the real PSTN leg. There
    is no real Twilio call here, so that REST call fails and is logged server-side — the
    call still ends cleanly (openai_ws closes, the WebSocket drops). The *decision* to
    transfer/hang up fires exactly as in production; only the PSTN action is a no-op.
  - Ctrl+C ends the call from your side at any time.
"""

import argparse
import asyncio
import base64
import json
import logging
import threading
from uuid import uuid4

import numpy as np
import sounddevice as sd
import websockets

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Telephony wire audio: G.711 mu-law, 8 kHz, mono, 20 ms frames. The mic/speaker run at
# the device's *native* rate (below) and we resample to/from 8 kHz — CoreAudio and,
# especially, Windows WASAPI often refuse to open an 8 kHz stream directly.
SAMPLE_RATE = 8000
FRAME_MS = 20

# --- G.711 mu-law codec (vectorized) --------------------------------------------------
# Standard Sun/ITU-T G.711 algorithm. Python 3.13+ dropped stdlib `audioop`, so the
# conversion is done here with numpy. _ULAW_ENCODE_EXP maps the top bits of a biased
# magnitude to its mu-law exponent (segment); the decode bias table is its inverse.
_ULAW_ENCODE_EXP = np.array(
    [0, 0] + [1] * 2 + [2] * 4 + [3] * 8 + [4] * 16 + [5] * 32 + [6] * 64 + [7] * 128,
    dtype=np.int32,
)
_ULAW_DECODE_BIAS = np.array([0, 132, 396, 924, 1980, 4092, 8316, 16764], dtype=np.int32)
_ULAW_BIAS = 0x84
_ULAW_CLIP = 32635


def linear_to_ulaw(pcm: np.ndarray) -> np.ndarray:
    """int16 PCM samples -> uint8 mu-law bytes."""
    sample = pcm.astype(np.int32)
    sign = (sample >> 8) & 0x80
    sample = np.where(sign != 0, -sample, sample)
    sample = np.minimum(sample, _ULAW_CLIP) + _ULAW_BIAS
    exponent = _ULAW_ENCODE_EXP[(sample >> 7) & 0xFF]
    mantissa = (sample >> (exponent + 3)) & 0x0F
    ulaw = ~(sign | (exponent << 4) | mantissa) & 0xFF
    return ulaw.astype(np.uint8)


def ulaw_to_linear(ulaw: np.ndarray) -> np.ndarray:
    """uint8 mu-law bytes -> int16 PCM samples."""
    u = (~ulaw.astype(np.int32)) & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    sample = _ULAW_DECODE_BIAS[exponent] + (mantissa << (exponent + 3))
    sample = np.where(sign != 0, -sample, sample)
    return sample.astype(np.int16)


def resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linear-interpolation resample of int16 mono audio. Adequate for voice testing;
    not studio quality (no anti-alias filter), but 8 kHz telephony is band-limited anyway."""
    if src_rate == dst_rate or len(samples) == 0:
        return samples
    n_out = round(len(samples) * dst_rate / src_rate)
    if n_out == 0:
        return np.zeros(0, dtype=np.int16)
    x_new = np.linspace(0, len(samples) - 1, n_out)
    return np.interp(x_new, np.arange(len(samples)), samples).astype(np.int16)


class PlaybackBuffer:
    """Thread-safe FIFO of int16 samples feeding the output stream callback.

    The WebSocket receive loop (asyncio thread) appends decoded audio; the sounddevice
    output callback (PortAudio thread) drains it, padding with silence on underrun.
    """

    def __init__(self) -> None:
        self._buf = np.zeros(0, dtype=np.int16)
        self._lock = threading.Lock()

    def add(self, samples: np.ndarray) -> None:
        with self._lock:
            self._buf = np.concatenate([self._buf, samples])

    def read(self, n: int) -> np.ndarray:
        with self._lock:
            out = self._buf[:n]
            self._buf = self._buf[n:]
        if len(out) < n:
            out = np.concatenate([out, np.zeros(n - len(out), dtype=np.int16)])
        return out

    def pending(self) -> int:
        with self._lock:
            return len(self._buf)


def _device_rate(device, kind: str) -> int:
    """The device's native sample rate; we resample to/from 8 kHz around it."""
    try:
        return int(sd.query_devices(device, kind)["default_samplerate"])
    except Exception:
        logger.warning("Could not query %s device rate; defaulting to 48000 Hz", kind)
        return 48000


async def run(url: str, input_device, output_device) -> None:
    loop = asyncio.get_running_loop()
    stream_sid = "MZ" + uuid4().hex
    call_sid = "CA" + uuid4().hex
    mic_queue: asyncio.Queue = asyncio.Queue()
    playback = PlaybackBuffer()

    in_rate = _device_rate(input_device, "input")
    out_rate = _device_rate(output_device, "output")
    in_blocksize = in_rate * FRAME_MS // 1000
    out_blocksize = out_rate * FRAME_MS // 1000
    logger.info("Mic %d Hz -> 8 kHz wire -> speaker %d Hz (resampling as needed)", in_rate, out_rate)

    def input_callback(indata, frames, time_info, status) -> None:
        if status:
            logger.debug("input status: %s", status)
        pcm8k = resample(indata[:, 0], in_rate, SAMPLE_RATE)
        payload = base64.b64encode(linear_to_ulaw(pcm8k).tobytes()).decode()
        loop.call_soon_threadsafe(mic_queue.put_nowait, payload)

    def output_callback(outdata, frames, time_info, status) -> None:
        if status:
            logger.debug("output status: %s", status)
        outdata[:, 0] = playback.read(frames)

    logger.info("Connecting to %s", url)
    async with websockets.connect(url) as ws:
        # Announce the "call" the way Twilio does, so relay.py picks up stream/call SIDs.
        await ws.send(json.dumps({
            "event": "start",
            "streamSid": stream_sid,
            "start": {"streamSid": stream_sid, "callSid": call_sid, "tracks": ["inbound"]},
        }))
        logger.info("Call started (stream_sid=%s). Sloane will greet you — start talking when she pauses.", stream_sid)

        input_stream = sd.InputStream(
            samplerate=in_rate, channels=1, dtype="int16",
            blocksize=in_blocksize, device=input_device, callback=input_callback,
        )
        output_stream = sd.OutputStream(
            samplerate=out_rate, channels=1, dtype="int16",
            blocksize=out_blocksize, device=output_device, callback=output_callback,
        )

        async def sender() -> None:
            try:
                while True:
                    payload = await mic_queue.get()
                    await ws.send(json.dumps({
                        "event": "media",
                        "streamSid": stream_sid,
                        "media": {"payload": payload},
                    }))
            except websockets.exceptions.ConnectionClosed:
                # Expected when the app ends the call and closes the socket first.
                pass

        async def echo_mark(mark: dict) -> None:
            # The app sends a "mark" after the transfer/goodbye audio and waits for it to
            # echo back before ending the call. Let playback drain first (so you actually
            # hear the goodbye) then echo, mirroring real Twilio's post-playback echo.
            deadline = loop.time() + 8.0
            while playback.pending() > 0 and loop.time() < deadline:
                await asyncio.sleep(0.05)
            await ws.send(json.dumps({"event": "mark", "streamSid": stream_sid, "mark": mark}))

        async def receiver() -> None:
            async for raw in ws:
                msg = json.loads(raw)
                event = msg.get("event")
                if event == "media":
                    ulaw = np.frombuffer(base64.b64decode(msg["media"]["payload"]), dtype=np.uint8)
                    playback.add(resample(ulaw_to_linear(ulaw), SAMPLE_RATE, out_rate))
                elif event == "mark":
                    asyncio.create_task(echo_mark(msg.get("mark", {})))

        input_stream.start()
        output_stream.start()
        sender_task = asyncio.create_task(sender())
        try:
            # receiver() returns when the app closes the WebSocket (call ended its side).
            await receiver()
            logger.info("Call ended by the app. Draining remaining audio...")
            while playback.pending() > 0:
                await asyncio.sleep(0.05)
        finally:
            sender_task.cancel()
            input_stream.stop(); input_stream.close()
            output_stream.stop(); output_stream.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Talk to Sloane from your mic (no Twilio).")
    parser.add_argument("--url", default="ws://localhost:8000/ws/twilio",
                        help="App WebSocket URL (default: ws://localhost:8000/ws/twilio)")
    parser.add_argument("--input-device", default=None,
                        help="Input device index or name (default: system default mic)")
    parser.add_argument("--output-device", default=None,
                        help="Output device index or name (default: system default speaker)")
    parser.add_argument("--list-devices", action="store_true",
                        help="List available audio devices and exit")
    args = parser.parse_args()

    if args.list_devices:
        print(sd.query_devices())
        return

    def _device(v):
        return int(v) if v is not None and v.isdigit() else v

    try:
        asyncio.run(run(args.url, _device(args.input_device), _device(args.output_device)))
    except KeyboardInterrupt:
        print("\nCall ended.")


if __name__ == "__main__":
    main()
