from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _disable_validation():
    return patch("app.api.twilio.settings.validate_twilio_signature", False)


def test_incoming_call_returns_stream_twiml():
    with _disable_validation():
        response = client.post("/twilio/incoming")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    body = response.text
    assert "<Connect>" in body
    assert "<Stream" in body
    assert "/ws/twilio" in body


def test_incoming_call_stream_url_matches_request_host():
    with _disable_validation():
        response = client.post("/twilio/incoming", headers={"host": "example.ngrok.io"})
    assert "example.ngrok.io/ws/twilio" in response.text


def test_incoming_call_stream_url_prefers_forwarded_host():
    with _disable_validation():
        response = client.post(
            "/twilio/incoming",
            headers={"host": "internal.local", "x-forwarded-host": "public.example.com"},
        )
    assert "public.example.com/ws/twilio" in response.text
    assert "internal.local" not in response.text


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


# --- Signature validation tests ---


def test_valid_signature_returns_twiml():
    with patch("app.api.twilio.settings.validate_twilio_signature", True):
        with patch("app.api.twilio._validator") as mock_validator:
            mock_validator.validate.return_value = True
            response = client.post(
                "/twilio/incoming",
                headers={"x-twilio-signature": "valid-sig", "host": "example.com"},
            )
    assert response.status_code == 200
    assert "<Stream" in response.text


def test_invalid_signature_returns_403():
    with patch("app.api.twilio.settings.validate_twilio_signature", True):
        with patch("app.api.twilio._validator") as mock_validator:
            mock_validator.validate.return_value = False
            response = client.post(
                "/twilio/incoming",
                headers={"x-twilio-signature": "bad-sig", "host": "example.com"},
            )
    assert response.status_code == 403


def test_missing_signature_returns_403():
    with patch("app.api.twilio.settings.validate_twilio_signature", True):
        with patch("app.api.twilio._validator") as mock_validator:
            mock_validator.validate.return_value = False
            response = client.post("/twilio/incoming", headers={"host": "example.com"})
    assert response.status_code == 403
    mock_validator.validate.assert_called_once()
    # The signature arg should be empty string when header is missing
    _, _, sig = mock_validator.validate.call_args[0]
    assert sig == ""


def test_validation_disabled_skips_check():
    with patch("app.api.twilio.settings.validate_twilio_signature", False):
        with patch("app.api.twilio._validator") as mock_validator:
            response = client.post("/twilio/incoming")
    assert response.status_code == 200
    mock_validator.validate.assert_not_called()


def test_valid_signature_uses_forwarded_host():
    with patch("app.api.twilio.settings.validate_twilio_signature", True):
        with patch("app.api.twilio._validator") as mock_validator:
            mock_validator.validate.return_value = True
            client.post(
                "/twilio/incoming",
                headers={
                    "x-twilio-signature": "sig",
                    "host": "internal:8000",
                    "x-forwarded-host": "public.example.com",
                },
            )
    url_arg = mock_validator.validate.call_args[0][0]
    assert url_arg == "https://public.example.com/twilio/incoming"
