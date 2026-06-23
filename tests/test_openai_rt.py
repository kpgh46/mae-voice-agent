import json
import pytest
from unittest.mock import AsyncMock, patch

from app.services.openai_rt import connect_session


@pytest.mark.anyio
async def test_connect_session_handles_session_created():
    mock_ws = AsyncMock()
    mock_ws.recv.return_value = json.dumps({"type": "session.created", "session": {}})

    async def mock_connect(*args, **kwargs):
        return mock_ws

    with patch("app.services.openai_rt.websockets.connect", mock_connect):
        ws = await connect_session()

    assert ws is mock_ws
    mock_ws.recv.assert_called_once()
    # Expect exactly 2 sends: session.update (config) then response.create (greeting trigger).
    assert mock_ws.send.call_count == 2
    first_call = json.loads(mock_ws.send.call_args_list[0][0][0])
    assert first_call["type"] == "session.update"
    assert "Sloane" in first_call["session"]["instructions"]
    second_call = json.loads(mock_ws.send.call_args_list[1][0][0])
    assert second_call["type"] == "response.create"


@pytest.mark.anyio
async def test_connect_session_raises_on_unexpected_event():
    mock_ws = AsyncMock()
    mock_ws.recv.return_value = json.dumps({"type": "error", "error": {}})

    async def mock_connect(*args, **kwargs):
        return mock_ws

    with patch("app.services.openai_rt.websockets.connect", mock_connect):
        with pytest.raises(RuntimeError, match="OpenAI connection failed"):
            await connect_session()

    mock_ws.close.assert_called_once()
