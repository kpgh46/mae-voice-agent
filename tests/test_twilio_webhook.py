from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_incoming_call_returns_stream_twiml():
    response = client.post("/twilio/incoming")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    body = response.text
    assert "<Connect>" in body
    assert "<Stream" in body
    assert "/ws/twilio" in body


def test_incoming_call_stream_url_matches_request_host():
    # Twilio dials back the stream URL, so it must match the public host (ngrok, load balancer, etc.).
    response = client.post("/twilio/incoming", headers={"host": "example.ngrok.io"})
    assert "example.ngrok.io/ws/twilio" in response.text


def test_ws_twilio_accepts_and_calls_relay():
    mock_openai_ws = MagicMock()
    relay_calls = []

    async def fake_relay(twilio_ws, openai_ws, collector=None):
        relay_calls.append(openai_ws)

    with patch("app.api.twilio.connect_session", new_callable=AsyncMock, return_value=mock_openai_ws):
        with patch("app.api.twilio.relay", fake_relay):
            with client.websocket_connect("/ws/twilio"):
                pass

    assert len(relay_calls) == 1
    assert relay_calls[0] is mock_openai_ws
