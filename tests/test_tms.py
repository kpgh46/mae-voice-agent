# All pickup numbers (1001–1004) are mock fixture IDs defined in tms.py's _mock_pickups().
from datetime import date, timedelta
from unittest.mock import patch

import httpx
import pytest

from app.services.tms import lookup_pickup

today = date.today()
tomorrow = today + timedelta(days=1)
two_days_ago = today - timedelta(days=2)


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%dT00:00:00.000")


# ── Mock-mode tests (USE_MOCK_TMS=true, the default) ──


def test_mock_scheduled_today():
    result = lookup_pickup(1001)
    assert result["branch"] == "SCHEDULED"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _fmt(today)
    assert result["ship_name"] == "KEYSTONE MANUFACTURING"
    assert result["ship_city"] == "PITTSBURGH"
    assert result["ship_state"] == "Pennsylvania"
    assert result["pkup_ready_tim"] == "09:00"
    assert result["pkup_close_tim"] == "15:30"


def test_mock_rolled():
    result = lookup_pickup(1002)
    assert result["branch"] == "ROLLED"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _fmt(tomorrow)
    assert result["pkup_ready_tim"] == "13:00"
    assert result["pkup_close_tim"] == "16:00"


def test_mock_no_freight_with_signature():
    result = lookup_pickup(1003)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["pkup_made_dte"] == _fmt(two_days_ago)
    assert result["pkup_made_tim"] == "10:30"
    assert result["signature"] == "J. ROBERTS"


def test_mock_no_freight_without_signature():
    result = lookup_pickup(1004)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["signature"] is None


def test_mock_not_found():
    result = lookup_pickup(999999)
    assert result["error"] == "not_found"
    assert result["pkup_nbr"] == 999999


# ── HTTP-mode tests (USE_MOCK_TMS=false → calls Azure Function) ──


RAW_FUNCTION_RESPONSE = {
    "pkup_nbr": 5001,
    "pkup_status": "CURRENT",
    "pkup_ready_dte": _fmt(today),
    "pkup_ready_tim": "10:00",
    "pkup_close_tim": "14:00",
    "pkup_made_dte": None,
    "pkup_made_tim": None,
    "ship_name": "ACME CORP",
    "ship_city": "COLUMBUS",
    "ship_state": "OH",
    "PUSeqStatus": None,
    "signature": None,
}


@pytest.fixture()
def _use_real_tms():
    with patch("app.services.tms.settings") as mock_settings:
        mock_settings.use_mock_tms = False
        mock_settings.tms_function_url = "https://func.example.com/api/lookup_pickup"
        mock_settings.tms_function_key = "test-key"
        yield mock_settings


@pytest.mark.usefixtures("_use_real_tms")
class TestHTTPMode:

    def test_successful_lookup(self):
        response = httpx.Response(200, json=RAW_FUNCTION_RESPONSE)
        with patch("app.services.tms.httpx.get", return_value=response) as mock_get:
            result = lookup_pickup(5001)
            mock_get.assert_called_once_with(
                "https://func.example.com/api/lookup_pickup",
                params={"pkup_nbr": 5001},
                headers={"x-functions-key": "test-key"},
                timeout=10,
            )
        assert result["ship_state"] == "Ohio"
        assert result["branch"] == "SCHEDULED"
        assert result["ship_name"] == "ACME CORP"

    def test_not_found_404(self):
        response = httpx.Response(404)
        with patch("app.services.tms.httpx.get", return_value=response):
            result = lookup_pickup(9999)
        assert result == {"error": "not_found", "pkup_nbr": 9999}

    def test_server_error_returns_tms_error(self):
        response = httpx.Response(500, text="Internal Server Error")
        with patch("app.services.tms.httpx.get", return_value=response):
            result = lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    def test_timeout_returns_tms_error(self):
        with patch("app.services.tms.httpx.get", side_effect=httpx.ConnectTimeout("timed out")):
            result = lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    def test_connection_error_returns_tms_error(self):
        with patch("app.services.tms.httpx.get", side_effect=httpx.ConnectError("refused")):
            result = lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}
