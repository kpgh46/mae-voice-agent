import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from pydantic_settings import BaseSettings


class TestBotSettings(BaseSettings):
    # Second Twilio number used as caller ID for the outbound test call
    test_bot_twilio_number: str = ""
    # Port for the local WebSocket server that Twilio streams audio to
    test_bot_port: int = 8001
    # Publicly reachable hostname Twilio will connect to (e.g. abc123.ngrok.io).
    # Must be reachable from Twilio's network — use ngrok or similar for local dev.
    test_bot_host: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


bot_settings = TestBotSettings()
