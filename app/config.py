from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    openai_api_key: str
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-realtime-1.5"
    whisper_model: str = "whisper-1"
    # "openai" (default, direct API) or "foundry" (Azure AI Foundry). Foundry support is
    # not implemented yet — see Handoff.md §6 for the auth/URL/session-config work needed
    # before selecting it. This flag exists so that work has one clear place to start.
    api_provider: str = "openai"

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    transfer_phone_number: str = ""

    agent_name: str = "Sloane"
    inbound_agent_name: str = "Quinn"
    agent_voice: str = "alloy"

    transcript_dir: str = "transcripts"
    transcript_backend: str = "local"
    transcript_blob_account: str = ""
    transcript_blob_container: str = "transcripts"
    validate_twilio_signature: bool = True

    # TMS Azure Function (replaces direct SQL when USE_MOCK_TMS is false)
    tms_function_url: str = ""
    tms_function_key: str = ""
    use_mock_tms: bool = True

    # Maximum digit count of a valid pickup number. When > 0, tms.lookup_pickup rejects a
    # longer number up front (the Realtime model has been seen to inflate a spoken number,
    # e.g. 1411560 -> 14115600). Pickup numbers are at most 7 digits. 0 disables the check.
    pickup_number_max_length: int = 7

    # Empty defaults: tms is mocked locally and transcripts write to filesystem; both require
    # real values in production.
    tms_connection_string: str = ""
    azure_storage_connection_string: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @model_validator(mode="after")
    def _check_twilio_auth_token(self):
        if self.validate_twilio_signature and not self.twilio_auth_token:
            raise ValueError(
                "TWILIO_AUTH_TOKEN is required when VALIDATE_TWILIO_SIGNATURE is true. "
                "Set the token or set VALIDATE_TWILIO_SIGNATURE=false for local dev."
            )
        return self


settings = Settings()
