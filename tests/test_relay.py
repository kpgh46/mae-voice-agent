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
async def test_second_not_found_forces_transfer_without_model_tool_call():
    """A second consecutive not_found lookup is a deterministic transfer condition — the app
    must execute the transfer itself once the forced response finishes, even if the model
    never calls transfer_to_agent (the bug this guards against: the model narrating the
    transfer instead of invoking the tool). Also guards the follow-up bug where the response
    that contained the *lookup_pickup* call fires its own response.done first — that must be
    ignored, and only the forced response's own response.done (matched by id) should trigger
    the transfer."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "transfer"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_1", 999999),
        _openai_tool_call_done("call_2", 888888),
        json.dumps({"type": "response.done", "response": {"id": "resp_lookup_call"}}),
        json.dumps({"type": "response.created", "response": {"id": "resp_forced"}}),
        json.dumps({"type": "response.done", "response": {"id": "resp_forced"}}),
    )
    lookup_results = [
        {"error": "not_found", "pkup_nbr": 999999},
        {"error": "not_found", "pkup_nbr": 888888},
    ]

    with patch.object(relay_module.tms, "lookup_pickup", new=AsyncMock(side_effect=lookup_results)):
        with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
            with patch("app.services.relay.settings") as mock_settings:
                mock_settings.transfer_phone_number = "+15550001234"
                mock_settings.twilio_account_sid = "AC_TEST"
                mock_settings.twilio_auth_token = "TOKEN"
                with patch.object(openai_ws, "closed", False):
                    await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")
    openai_ws.close.assert_called()

    # The response.create after the second not_found must force tool_choice: none —
    # the model doesn't get a say in whether to transfer.
    forced_response_create = json.loads(openai_ws.send.call_args_list[-1][0][0])
    assert forced_response_create == {"type": "response.create", "response": {"tool_choice": "none"}}


@pytest.mark.anyio
async def test_tms_error_forces_transfer_without_model_tool_call():
    """A tms_error result (e.g. ambiguous pickup rows) is a deterministic transfer condition,
    same as a second not_found — the app transfers directly without needing the model to
    call transfer_to_agent."""
    twilio_ws = _make_twilio_ws(
        _twilio_event(event="start", start={"streamSid": "SID_T", "callSid": "CA_TEST_123"}),
        _twilio_event(event="mark", mark={"name": "transfer"}),
        asyncio.CancelledError(),
    )
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_1", 1007),
        json.dumps({"type": "response.done", "response": {"id": "resp_lookup_call"}}),
        json.dumps({"type": "response.created", "response": {"id": "resp_forced"}}),
        json.dumps({"type": "response.done", "response": {"id": "resp_forced"}}),
    )

    with patch.object(
        relay_module.tms, "lookup_pickup", new=AsyncMock(return_value={"error": "tms_error", "pkup_nbr": 1007})
    ):
        with patch("app.services.relay._transfer_call", new=AsyncMock()) as mock_transfer:
            with patch("app.services.relay.settings") as mock_settings:
                mock_settings.transfer_phone_number = "+15550001234"
                mock_settings.twilio_account_sid = "AC_TEST"
                mock_settings.twilio_auth_token = "TOKEN"
                with patch.object(openai_ws, "closed", False):
                    await relay(twilio_ws, openai_ws)

    mock_transfer.assert_called_once_with("CA_TEST_123", "+15550001234")


@pytest.mark.anyio
async def test_first_not_found_does_not_force_transfer():
    """A single not_found is not a transfer condition — the model should get an unforced
    response.create so it can ask Quinn to confirm the number, per the retry-once rule."""
    twilio_ws = _make_twilio_ws(_start_event(), asyncio.CancelledError())
    openai_ws = _make_openai_ws(
        _openai_tool_call_done("call_1", 999999),
        ConnectionClosedOK(None, None),
    )

    with patch.object(
        relay_module.tms, "lookup_pickup", new=AsyncMock(return_value={"error": "not_found", "pkup_nbr": 999999})
    ):
        with patch.object(openai_ws, "closed", False):
            await relay(twilio_ws, openai_ws)

    response_create = json.loads(openai_ws.send.call_args_list[-1][0][0])
    assert response_create == {"type": "response.create"}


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
