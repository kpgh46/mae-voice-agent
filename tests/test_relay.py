import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosedOK

from app.services.relay import relay
import app.services.relay as relay_module


def _twilio_event(**kwargs) -> str:
    return json.dumps(kwargs)


def _start_event(stream_sid: str = "SID123") -> str:
    return _twilio_event(event="start", start={"streamSid": stream_sid})


def _media_event(payload: str = "AUDIO_PAYLOAD") -> str:
    return _twilio_event(event="media", media={"payload": payload})


def _stop_event() -> str:
    return _twilio_event(event="stop")


def _openai_audio_delta(delta: str = "RESPONSE_AUDIO") -> str:
    return json.dumps({"type": "response.output_audio.delta", "delta": delta})


def _openai_tool_call_done(call_id: str = "call_123", pkup_nbr: int = 1001) -> str:
    return json.dumps({
        "type": "response.function_call_arguments.done",
        "call_id": call_id,
        "name": "lookup_pickup",
        "arguments": json.dumps({"pkup_nbr": pkup_nbr}),
    })


def _openai_transfer_call_done(call_id: str = "call_transfer_1") -> str:
    return json.dumps({
        "type": "response.function_call_arguments.done",
        "call_id": call_id,
        "name": "transfer_to_agent",
        "arguments": "{}",
    })


def _openai_audio_transcript_done(transcript: str) -> str:
    return json.dumps({"type": "response.output_audio_transcript.done", "transcript": transcript})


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
    # CancelledError simulates the OpenAI pump being cancelled by FIRST_COMPLETED when Twilio stops.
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
    """response.output_audio.delta from OpenAI is forwarded back to Twilio as a media event."""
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
    twilio_ws = AsyncMock()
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
    """OpenAI events other than response.output_audio.delta are not forwarded to Twilio."""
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


@pytest.mark.anyio
async def test_tool_call_lookup_pickup_sends_result_to_openai():
    """A lookup_pickup tool call triggers a function_call_output + response.create sent to OpenAI."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_abc", 1001),
        ConnectionClosedOK(None, None),
    )
    mock_result = {"pkup_status": "CURRENT", "ship_name": "ACME MANUFACTURING"}

    with patch.object(relay_module.tms, "lookup_pickup", new=AsyncMock(return_value=mock_result)):
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    assert openai_ws.send.call_count == 2
    item_create = json.loads(openai_ws.send.call_args_list[0][0][0])
    assert item_create["type"] == "conversation.item.create"
    assert item_create["item"]["type"] == "function_call_output"
    assert item_create["item"]["call_id"] == "call_abc"
    assert json.loads(item_create["item"]["output"]) == mock_result

    response_create = json.loads(openai_ws.send.call_args_list[1][0][0])
    assert response_create["type"] == "response.create"

    twilio_ws.send_text.assert_not_called()


@pytest.mark.anyio
async def test_tool_call_passes_pickup_number_to_tms():
    """The pickup number from the tool call arguments is passed to tms.lookup_pickup."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_xyz", 1002),
        ConnectionClosedOK(None, None),
    )

    with patch.object(relay_module.tms, "lookup_pickup", new=AsyncMock(return_value={})) as mock_lookup:
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    mock_lookup.assert_called_once_with(1002)


@pytest.mark.anyio
async def test_audio_forwarding_unaffected_by_tool_call():
    """Audio events before and after a tool call are still forwarded to Twilio."""
    twilio_ws = _make_twilio_ws(_start_event("SID_X"), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_audio_delta("AUDIO_BEFORE"),
        _openai_tool_call_done(),
        _openai_audio_delta("AUDIO_AFTER"),
        ConnectionClosedOK(None, None),
    )

    with patch.object(relay_module.tms, "lookup_pickup", new=AsyncMock(return_value={})):
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    audio_sends = twilio_ws.send_text.call_args_list
    assert len(audio_sends) == 2
    assert json.loads(audio_sends[0][0][0])["media"]["payload"] == "AUDIO_BEFORE"
    assert json.loads(audio_sends[1][0][0])["media"]["payload"] == "AUDIO_AFTER"


@pytest.mark.anyio
async def test_malformed_tool_call_does_not_crash_relay():
    """A tool call event missing arguments or pickup_number is logged and skipped."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        json.dumps({"type": "response.function_call_arguments.done", "name": "lookup_pickup"}),
        ConnectionClosedOK(None, None),
    )

    with patch.object(openai_ws, "closed", False):
        await relay(twilio_ws, openai_ws)

    # Call survived — no send to OpenAI, no audio to Twilio
    openai_ws.send.assert_not_called()
    twilio_ws.send_text.assert_not_called()


@pytest.mark.anyio
async def test_transfer_to_agent_calls_twilio_and_closes_openai():
    """transfer_to_agent tool call invokes Twilio REST API with the correct call SID and
    transfer number, then closes the OpenAI WebSocket."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "transfer"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_transfer_call_done("call_t1"),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch("app.services.relay.settings") as mock_settings:
            mock_settings.transfer_phone_number = "+15550001234"
            mock_settings.twilio_account_sid = "AC_TEST"
            mock_settings.twilio_auth_token = "TOKEN"
            with patch.object(openai_ws, "closed", False):
                await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")
    openai_ws.close.assert_called()


@pytest.mark.anyio
async def test_transfer_line_in_transcript_triggers_transfer_without_tool_call():
    """Sloane speaking the exact transfer script line is itself the transfer trigger — the
    app must execute the transfer as soon as that line is heard, even if the model never
    calls transfer_to_agent afterward (the bug this guards against: the model narrating
    the transfer instead of invoking the tool, or invoking it much later after a long,
    confusing silence)."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "transfer"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_audio_transcript_done(
            "I'm not able to complete this one myself, so I'm going to route you to our main "
            "menu — please select Option 3 to reach an agent who can help."
        ),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch("app.services.relay.settings") as mock_settings:
            mock_settings.transfer_phone_number = "+15550001234"
            mock_settings.twilio_account_sid = "AC_TEST"
            mock_settings.twilio_auth_token = "TOKEN"
            with patch.object(openai_ws, "closed", False):
                await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")
    openai_ws.close.assert_called()


@pytest.mark.anyio
async def test_transfer_line_and_tool_call_together_only_transfer_once():
    """When the model both speaks the line and calls transfer_to_agent (the normal, working
    case), the transfer must still only execute once."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "transfer"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_audio_transcript_done(
            "I'm not able to complete this one myself — please select Option 3 to reach an agent who can help."
        ),
        _openai_transfer_call_done("call_t1"),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch("app.services.relay.settings") as mock_settings:
            mock_settings.transfer_phone_number = "+15550001234"
            mock_settings.twilio_account_sid = "AC_TEST"
            mock_settings.twilio_auth_token = "TOKEN"
            with patch.object(openai_ws, "closed", False):
                await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")


@pytest.mark.anyio
async def test_unrelated_transcript_does_not_trigger_transfer():
    """Ordinary spoken responses (no mention of the transfer script) must not trigger a
    transfer — the substring match should only fire on the actual script line."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_audio_transcript_done("Sure, what's the pickup number?"),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    mock_transfer.assert_not_called()


@pytest.mark.anyio
async def test_goodbye_line_triggers_hangup():
    """Sloane speaking the exact closing line ('Step 7 — Closing' in system.py) must hang
    up the call via the Twilio REST API — otherwise a successful call has no way to end
    short of Quinn hanging up herself or the 120s watchdog transferring it to a live agent,
    which is the wrong outcome for a call that already succeeded."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "goodbye"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_audio_transcript_done("Thank you for calling Pitt Ohio. Have a great day."),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._hangup_call", new=AsyncMock()) as mock_hangup:
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    mock_hangup.assert_called_once_with("CA_TEST_123")
    openai_ws.close.assert_called()


@pytest.mark.anyio
async def test_goodbye_line_does_not_also_trigger_transfer():
    """The goodbye and transfer lines are mutually exclusive script branches — hearing the
    goodbye line must hang up, not transfer."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "goodbye"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_audio_transcript_done("Thank you for calling Pitt Ohio. Have a great day."),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._hangup_call", new=AsyncMock()):
        with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
            with patch.object(openai_ws, "closed", False):
                await relay(twilio_ws, openai_ws)

    mock_transfer.assert_not_called()


@pytest.mark.anyio
async def test_call_timeout_watchdog_forces_transfer():
    """A call that runs longer than the watchdog timeout is transferred automatically as a
    last-resort backstop, even with no other signal that a transfer was ever warranted."""
    no_more_twilio_events = asyncio.Event()
    call_state = {"started": False}

    async def _receive_text():
        if not call_state["started"]:
            call_state["started"] = True
            return _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"})
        if call_state.get("marked"):
            await no_more_twilio_events.wait()
        call_state["marked"] = True
        return _twilio_event(event="mark", mark={"name": "transfer"})

    twilio_ws = AsyncMock()
    twilio_ws.receive_text.side_effect = _receive_text

    async def _recv_hang():
        await asyncio.Event().wait()

    openai_ws = AsyncMock()
    openai_ws.recv.side_effect = _recv_hang
    openai_ws.closed = False

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch("app.services.relay.settings") as mock_settings:
            mock_settings.transfer_phone_number = "+15550001234"
            mock_settings.twilio_account_sid = "AC_TEST"
            mock_settings.twilio_auth_token = "TOKEN"
            with patch("app.services.relay.CALL_TIMEOUT_SECONDS", 0.05):
                await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")


@pytest.mark.anyio
async def test_transfer_proceeds_after_timeout_if_mark_never_echoed():
    """If Twilio never echoes the playback mark (e.g. the echo is lost), the transfer still
    proceeds once the fallback timeout elapses instead of hanging forever."""
    remaining = iter([
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
    ])
    no_more_twilio_events = asyncio.Event()

    async def _receive_text():
        try:
            return next(remaining)
        except StopIteration:
            await no_more_twilio_events.wait()  # Twilio sends nothing else for the rest of the test

    twilio_ws = AsyncMock()
    twilio_ws.receive_text.side_effect = _receive_text
    openai_ws = _make_openai_ws(
        _openai_transfer_call_done("call_t1"),
        ConnectionClosedOK(None, None),
    )

    with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
        with patch("app.services.relay.settings") as mock_settings:
            mock_settings.transfer_phone_number = "+15550001234"
            mock_settings.twilio_account_sid = "AC_TEST"
            mock_settings.twilio_auth_token = "TOKEN"
            with patch("app.services.relay.TRANSFER_MARK_TIMEOUT_SECONDS", 0.05):
                with patch.object(openai_ws, "closed", False):
                    await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")
    openai_ws.close.assert_called()


@pytest.mark.anyio
async def test_unexpected_tms_exception_sends_error_output_and_call_survives():
    """An unexpected exception from tms.lookup_pickup sends a failure function_call_output
    so Sloane can respond rather than the call going silent."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_err", 9999),
        ConnectionClosedOK(None, None),
    )

    with patch.object(relay_module.tms, "lookup_pickup", new=AsyncMock(side_effect=RuntimeError("DB connection lost"))):
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    # Relay must send two messages: function_call_output (error) + response.create
    assert openai_ws.send.call_count == 2

    item_create = json.loads(openai_ws.send.call_args_list[0][0][0])
    assert item_create["type"] == "conversation.item.create"
    assert item_create["item"]["type"] == "function_call_output"
    assert item_create["item"]["call_id"] == "call_err"
    output = json.loads(item_create["item"]["output"])
    assert "error" in output

    response_create = json.loads(openai_ws.send.call_args_list[1][0][0])
    assert response_create["type"] == "response.create"
