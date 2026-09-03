# All pickup numbers (7-digit, 1411xxx/1412xxx) are mock fixture IDs defined in tms.py's _mock_pickups().
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import settings
from app.services.tms import lookup_pickup

pytestmark = pytest.mark.anyio

today = date.today()
tomorrow = today + timedelta(days=1)
two_days_ago = today - timedelta(days=2)


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%dT00:00:00.000")


def _humanized(d: date) -> str:
    return d.strftime("%B %-d, %Y")


# ── Mock-mode tests (USE_MOCK_TMS=true, the default) ──


async def test_mock_pending_today():
    result = await lookup_pickup(1411560)
    assert result["branch"] == "PENDING"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _humanized(today)
    assert result["ship_name"] == "KEYSTONE MANUFACTURING"
    assert result["ship_city"] == "PITTSBURGH"
    assert result["ship_state"] == "Pennsylvania"
    assert result["pkup_ready_tim"] == "09:00"
    assert result["pkup_close_tim"] == "15:30"


async def test_mock_pending_future_date():
    result = await lookup_pickup(1411089)
    assert result["branch"] == "PENDING"
    assert result["pkup_status"] == "CURRENT"
    assert result["pkup_ready_dte"] == _humanized(tomorrow)
    assert result["pkup_ready_tim"] == "13:00"
    assert result["pkup_close_tim"] == "16:00"


async def test_mock_no_freight_code_89_with_signature():
    result = await lookup_pickup(1415006)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 89
    assert result["pkup_made_dte"] == _humanized(two_days_ago)
    assert result["pkup_made_tim"] == "10:30"
    assert result["signature"] == "J. ROBERTS"


async def test_mock_no_freight_code_56_without_signature():
    result = await lookup_pickup(1411204)
    assert result["branch"] == "NO_FREIGHT"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 56
    assert result["signature"] is None


async def test_mock_transfer_code_2():
    result = await lookup_pickup(1411677)
    assert result["branch"] == "TRANSFER"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 2


async def test_mock_transfer_code_53():
    result = await lookup_pickup(1412008)
    assert result["branch"] == "TRANSFER"
    assert result["pkup_status"] == "COMPLETE"
    assert result["PUSeqStatus"] == 53


async def test_mock_ambiguous_pkupship_count_wins_over_no_freight_code():
    # 1412345 has PUSeqStatus=89 (would be NO_FREIGHT) AND pkupship_count=2 —
    # the ambiguity check must win; the record must not be branched at all.
    result = await lookup_pickup(1412345)
    assert result == {"error": "tms_error", "pkup_nbr": 1412345}
    assert "branch" not in result


async def test_mock_not_found():
    # 1499999 is 7 digits (passes the max-length guard) but absent from the mock set.
    result = await lookup_pickup(1499999)
    assert result["error"] == "not_found"
    assert result["pkup_nbr"] == 1499999


# ── Max-length safety net (PICKUP_NUMBER_MAX_LENGTH) ──


async def test_max_length_guard_rejects_too_long():
    # The observed corruption: 1411560 spoken, 14115600 (8 digits) queried.
    with patch.object(settings, "pickup_number_max_length", 7):
        result = await lookup_pickup(14115600)
    assert result == {"error": "not_found", "pkup_nbr": 14115600}


async def test_max_length_guard_allows_at_or_under_max():
    with patch.object(settings, "pickup_number_max_length", 7):
        result = await lookup_pickup(1411089)
    assert result["branch"] == "PENDING"


async def test_max_length_guard_disabled_does_not_filter():
    with patch.object(settings, "pickup_number_max_length", 0):
        result = await lookup_pickup(1411089)
    assert result["branch"] == "PENDING"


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
    "pkupship_count": 1,
}


@pytest.fixture()
def _use_real_tms():
    with patch("app.services.tms.settings") as mock_settings:
        mock_settings.use_mock_tms = False
        mock_settings.tms_function_url = "https://func.example.com/api/lookup_pickup"
        mock_settings.tms_function_key = "test-key"
        mock_settings.pickup_number_max_length = 0
        yield mock_settings


@pytest.mark.usefixtures("_use_real_tms")
class TestHTTPMode:

    async def test_successful_lookup(self):
        response = httpx.Response(200, json=RAW_FUNCTION_RESPONSE)
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
            mock_client.get.assert_called_once_with(
                "https://func.example.com/api/lookup_pickup",
                params={"pkup_nbr": 5001},
                headers={"x-functions-key": "test-key"},
                timeout=10,
            )
        assert result["ship_state"] == "Ohio"
        assert result["branch"] == "PENDING"
        assert result["ship_name"] == "ACME CORP"

    async def test_ambiguous_pkupship_count_returns_tms_error(self):
        response = httpx.Response(
            200, json={**RAW_FUNCTION_RESPONSE, "pkupship_count": 2}
        )
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    async def test_not_found_404(self):
        response = httpx.Response(404)
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(9999)
        assert result == {"error": "not_found", "pkup_nbr": 9999}

    async def test_server_error_returns_tms_error(self):
        response = httpx.Response(500, text="Internal Server Error")
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    async def test_timeout_returns_tms_error(self):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.side_effect = httpx.ConnectTimeout("timed out")
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    async def test_connection_error_returns_tms_error(self):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.side_effect = httpx.ConnectError("refused")
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    async def test_invalid_json_returns_tms_error(self):
        response = httpx.Response(200, text="<html>not json</html>")
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}

    async def test_missing_fields_returns_tms_error(self):
        response = httpx.Response(200, json={"unexpected": "schema"})
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = response
        with patch("app.services.tms.httpx.AsyncClient", return_value=mock_client):
            result = await lookup_pickup(5001)
        assert result == {"error": "tms_error", "pkup_nbr": 5001}
