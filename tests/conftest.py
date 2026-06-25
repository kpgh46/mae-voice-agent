import os

# Provide required settings for test runs so Pydantic validation passes at import time.
# These values are never sent to real services in tests (all external calls are mocked).
os.environ.setdefault("OPENAI_API_KEY", "test-placeholder-key")
os.environ.setdefault("USE_MOCK_TMS", "true")
os.environ.setdefault("VALIDATE_TWILIO_SIGNATURE", "false")
