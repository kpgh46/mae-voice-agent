import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosedOK

from app.services.relay import relay


def _twilio_event(**kwargs) -> str:
    return json.dumps(kwargs)


def _start_event(stream_sid: str = "SID123") -> str:
    return _twilio_event(event="start", start={"streamSid": stream_sid})


def _media_event(payload: str = "AUDIO_PAYLOAD") -> str:
    return _twilio_event(event="media", media={"payload": payload})


def _stop_event() -> str:
    return _twilio_event(event="stop")


def _openai_audio_delta(delta: str = "RESPONSE_AUDIO") -> str:
    return json.dumps({"type": "response.audio.delta", "delta": delta})


def _make_openai_ws(*recv_returns) -> AsyncMock:
    mock = AsyncMock()
    mock.recv.side_effect = list(recv_returns)
    mock.closed = False
    return mock


def _make_twilio_ws(*receive_returns) -> AsyncMock:
    mock = AsyncMock()
    mock.receive_text.side_effect = list(receive_returns)
    return mock


@pytest.mark.anyio
async def test_twilio_audio_forwarded_to_openai():
    """media events from Twilio are forwarded to OpenAI as input_audio_buffer.append."""
    twilio_ws = _make_twilio_ws(
        _start_event(),
        _media_event("CHUNK_1"),
        _stop_event(),
    )
    # OpenAI side blocks until cancelled after Twilio stops
    openai_ws = _make_openai_ws(asyncio.CancelledError())

    with patch.object(openai_ws, "closed", False):
        await relay(twilio_ws, openai_ws)

    openai_ws.send.assert_called_once()
    sent = json.loads(openai_ws.send.call_args[0][0])
    assert sent["type"] == "input_audio_buffer.append"
    assert sent["audio"] == "CHUNK_1"


@pytest.mark.anyio
async def test_multiple_twilio_media_chunks_all_forwarded():
    """All media chunks before stop are forwarded."""
    twilio_ws = _make_twilio_ws(
        _start_event(),
        _media_event("CHUNK_A"),
        _media_event("CHUNK_B"),
        _stop_event(),
    )
    openai_ws = _make_openai_ws(asyncio.CancelledError())

    with patch.object(openai_ws, "closed", False):
        await relay(twilio_ws, openai_ws)

    assert openai_ws.send.call_count == 2
    payloads = [json.loads(c[0][0])["audio"] for c in openai_ws.send.call_args_list]
    assert payloads == ["CHUNK_A", "CHUNK_B"]


@pytest.mark.anyio
async def test_openai_audio_forwarded_to_twilio():
    """response.audio.delta from OpenAI is forwarded back to Twilio as a media event."""
    # Twilio side: send start then block until cancelled
    twilio_ws = _make_twilio_ws(
        _start_event("STREAM_99"),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_audio_delta("RESP_AUDIO"),
        ConnectionClosedOK(None, None),
    )

    with patch.object(openai_ws, "closed", False):
        await relay(twilio_ws, openai_ws)

    twilio_ws.send_text.assert_called_once()
    sent = json.loads(twilio_ws.send_text.call_args[0][0])
    assert sent["event"] == "media"
    assert sent["streamSid"] == "STREAM_99"
    assert sent["media"]["payload"] == "RESP_AUDIO"


@pytest.mark.anyio
async def test_twilio_disconnect_cancels_openai_pump():
    """WebSocketDisconnect from Twilio causes relay to exit cleanly."""
    twilio_ws = _make_twilio_ws(
        _start_event(),
        WebSocketDisconnect(code=1000),
    )
    received = []

    async def blocking_recv():
        await asyncio.sleep(10)  # simulate blocking; will be cancelled
        return "{}"

    openai_ws = AsyncMock()
    openai_ws.recv.side_effect = blocking_recv
    openai_ws.closed = False

    await relay(twilio_ws, openai_ws)

    # relay() returns without hanging — test passing is the assertion


@pytest.mark.anyio
async def test_openai_disconnect_cancels_twilio_pump():
    """ConnectionClosed from OpenAI causes relay to exit cleanly."""
    received = []

    async def blocking_receive():
        await asyncio.sleep(10)
        return _stop_event()

    twilio_ws = AsyncMock()
    twilio_ws.receive_text.side_effect = [
        _start_event(),
        blocking_receive,  # second call blocks
    ]
    # Make it actually block on the second call
    call_count = 0

    async def twilio_receive():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _start_event()
        await asyncio.sleep(10)

    twilio_ws.receive_text.side_effect = twilio_receive
    openai_ws = _make_openai_ws(ConnectionClosedOK(None, None))

    await relay(twilio_ws, openai_ws)


@pytest.mark.anyio
async def test_openai_ws_closed_on_relay_exit():
    """OpenAI WebSocket is closed when relay exits."""
    twilio_ws = _make_twilio_ws(
        _start_event(),
        _stop_event(),
    )
    openai_ws = _make_openai_ws(asyncio.CancelledError())
    openai_ws.closed = False

    await relay(twilio_ws, openai_ws)

    openai_ws.close.assert_called_once()


@pytest.mark.anyio
async def test_non_media_openai_events_ignored():
    """OpenAI events other than response.audio.delta are not forwarded to Twilio."""
    twilio_ws = _make_twilio_ws(
        _start_event(),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        json.dumps({"type": "session.updated"}),
        json.dumps({"type": "response.created"}),
        ConnectionClosedOK(None, None),
    )

    with patch.object(openai_ws, "closed", False):
        await relay(twilio_ws, openai_ws)

    twilio_ws.send_text.assert_not_called()
