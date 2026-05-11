from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_incoming_call_returns_twiml():
    response = client.post("/twilio/incoming")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    body = response.text
    assert "<Response>" in body
    assert "<Say>" in body
